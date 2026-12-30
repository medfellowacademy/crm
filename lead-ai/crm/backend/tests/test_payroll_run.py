"""The monthly payroll: company rules, what stops a month being locked, and who may do it."""

from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import attendance
import payroll_router
import payroll_run as pr
import payroll_run_router
import rbac

M = "2026-12"                       # 31 days, Sundays 6 13 20 27
END = date(2026, 12, 31)
RAVI = {"id": 1, "email": "Ravi@x.in", "full_name": "Ravi", "is_active": True, "monthly_salary": 31000, "date_of_joining": None}


def rec(day, status="present", start=None, end=None, **more):
    t = lambda h: f"2026-12-{day:02d}T{h}:00+00:00" if h else None  # noqa: E731
    return {"user_email": "ravi@x.in", "date": f"2026-12-{day:02d}", "status": status, "check_in_at": t(start), "check_out_at": t(end), **more}


def month_of(*skip, swap=()):
    swap = {int(r["date"][8:]): r for r in swap}
    return [swap.get(d, rec(d)) for d in range(1, 32) if date(2026, 12, d).weekday() != 6 and d not in skip]


def row(records, today=END, user=RAVI, advances=(), recoveries=(), opening=0.0, adj=None, festivals=()):
    return pr.person_row(user, M, records, set(festivals), today, list(advances), list(recoveries), opening, adj)


class TestDays:
    def test_full_month_is_full_pay(self):
        r = row(month_of())
        assert r["net_salary"] == 31000 and r["days_absent"] == 0 and not r["stop"] and not r["warn"]

    def test_one_paid_leave_then_loss_of_pay_even_with_more_saved(self):
        r = row(month_of(1, 2, 3), opening=2.0)
        assert r["days_absent"] == 3 and r["leaves_used"] == 1 and r["effective_absent"] == 2
        assert r["net_salary"] == 29000 and r["leave_closing"] == 2

    @pytest.mark.parametrize("end,half", [("09:59", 1), ("10:00", 1), ("10:01", 0)])
    def test_four_hours_or_less_is_half_a_day(self, end, half):
        r = row(month_of(8, swap=[rec(1, "left_early", "06:00", end)]))
        assert r["half_days"] == half and r["effective_absent"] == half * 0.5
        assert r["net_salary"] == 31000 - half * 500

    def test_what_an_admin_marked_beats_the_hours(self):
        r = row(month_of(swap=[rec(1, "present", "06:00", "07:00", marked_by="boss@x.in"), rec(2, "half_day", marked_by="boss@x.in")]))
        assert r["half_days"] == 1 and r["leaves_used"] == 0.5 and r["net_salary"] == 31000

    def test_late_never_cuts_pay(self):
        r = row(month_of(swap=[rec(d, "late", "07:00", "15:00") for d in (1, 2, 3, 4)]))
        assert r["days_late"] == 4 and r["net_salary"] == 31000

    def test_festivals_are_paid(self):
        r = row(month_of(25), festivals=["2026-12-25"])
        assert r["paid_festival_days"] == 1 and r["days_absent"] == 0

    def test_a_day_that_is_not_over_is_not_absent(self):
        assert row(month_of(30, 31), today=date(2026, 12, 30))["days_absent"] == 0
        assert row(month_of(30, 31), today=END)["days_absent"] == 1

    def test_missing_check_out_is_paid_and_pointed_out(self):
        r = row(month_of(swap=[rec(1, "present", "06:00")]))
        assert r["net_salary"] == 31000 and "1 missing check-out" in r["warn"][0]

    def test_someone_who_joined_mid_month(self):
        joined = {**RAVI, "date_of_joining": "2026-12-16"}
        r = row([x for x in month_of() if x["date"] >= "2026-12-16"], user=joined)
        assert r["days_not_employed"] == 15 and r["days_absent"] == 0 and r["net_salary"] == 16000

    def test_missing_joining_date_is_pointed_out(self):
        assert any("no joining date" in w for w in row([x for x in month_of() if x["date"] >= "2026-12-16"])["warn"])

    def test_someone_who_stopped_coming_is_pointed_out(self):
        assert any("Not seen since 04/12" in w for w in row([x for x in month_of() if x["date"] <= "2026-12-04"])["warn"])


class TestStops:
    def test_nobody_silently_gets_nothing(self):
        r = row([])
        assert "No attendance at all" in r["stop"][0]
        assert row([], adj={"full_attendance": True})["net_salary"] == 31000

    def test_no_salary(self):
        assert row(month_of(), user={**RAVI, "monthly_salary": None})["stop"] == ["No monthly salary saved"]

    def test_left_out_has_nothing_to_fix(self):
        assert row([], adj={"skip": True})["stop"] == []


def adv(i, amount, given="2026-12-01", **more):
    return {"id": i, "user_email": "ravi@x.in", "amount": amount, "given_date": given, "status": "pending", "deduct_month": None, "monthly_amount": None, **more}


class TestAdvances:
    def test_instalments_until_it_is_paid_back(self):
        a = adv(1, 25000, monthly_amount=10000)
        assert row(month_of(), advances=[a])["advance_deduction"] == 10000
        done = [{"advance_id": 1, "month": m, "amount": 10000} for m in ("2026-10", "2026-11")]
        r = row(month_of(), advances=[a], recoveries=done)
        assert r["advance_deduction"] == 5000 and r["recoveries"] == [{"advance_id": 1, "amount": 5000}]

    def test_waits_for_its_month(self):
        assert row(month_of(), advances=[adv(1, 5000, deduct_month="2027-01")])["advance_deduction"] == 0

    def test_settled_on_an_old_slip(self):
        assert row(month_of(), advances=[adv(1, 5000, status="deducted")])["advance_owed"] == 0

    def test_never_takes_more_than_the_pay(self):
        r = row(month_of(), advances=[adv(1, 20000), adv(2, 20000, "2026-12-05")])
        assert r["advance_deduction"] == 31000 and r["net_salary"] == 0
        assert r["recoveries"] == [{"advance_id": 1, "amount": 20000}, {"advance_id": 2, "amount": 11000}]
        assert any("whole salary" in w for w in r["warn"])

    def test_amount_typed_by_hand(self):
        r = row(month_of(), advances=[adv(1, 20000)], adj={"advance_deduction": 0})
        assert r["advance_deduction"] == 0 and r["recoveries"] == []
        r = row(month_of(), advances=[adv(1, 20000, monthly_amount=1000), adv(2, 9000, deduct_month="2027-02")], adj={"advance_deduction": 25000})
        assert r["recoveries"] == [{"advance_id": 1, "amount": 20000}, {"advance_id": 2, "amount": 5000}]

    def test_a_reopened_month_works_out_the_same(self):
        a = adv(1, 5000, status="deducted")
        assert row(month_of(), advances=[a], recoveries=[{"advance_id": 1, "month": M, "amount": 5000}])["advance_deduction"] == 5000


class TestMoney:
    def test_extras_are_added(self):
        r = row(month_of(), adj={"allowance": 2000, "reimbursement": 600})
        assert r["net_salary"] == 33600 and r["incentive_amount"] == 0

    def test_leave_above_three_is_paid_out(self):
        r = row(month_of(), opening=3.0)
        assert r["leave_closing"] == 3 and r["leave_payout_days"] == 1 and r["net_salary"] == 32000

    def test_build_carries_leave_over_a_missed_month_and_ignores_case(self):
        leaves = [{"user_email": "ravi@x.in", "month": "2026-10", "closing_balance": 2}, {"user_email": "ravi@x.in", "month": "2026-09", "closing_balance": 1}]
        gone = {**RAVI, "id": 2, "email": "old@x.in", "is_active": False}
        rows = pr.build(M, END, [RAVI, gone], month_of(), [], [], [], leaves, [])
        assert len(rows) == 1 and rows[0]["leave_opening"] == 2 and rows[0]["net_salary"] == 31000


# ── endpoints ────────────────────────────────────────────────────────────────

OPS = {"eq": lambda a, b: a == b, "lt": lambda a, b: a < b, "gt": lambda a, b: a > b, "gte": lambda a, b: a >= b, "lte": lambda a, b: a <= b}


class Query:
    def __init__(self, db, name): self.db, self.name, self.f, self.op, self.span = db, name, [], ("select", None), None
    def __getattr__(self, name):
        if name in OPS:
            return lambda c, v: (self.f.append((name, c, v)), self)[1]
        if name in ("insert", "update", "upsert"):
            return lambda row, **k: (setattr(self, "op", (name, row)), self)[1]
        return lambda *a, **k: self

    def range(self, a, b): self.span = (a, b); return self
    def delete(self): self.op = ("delete", None); return self

    def execute(self):
        rows = self.db.tables.setdefault(self.name, [])
        hit = [r for r in rows if all(OPS[o](r.get(c), v) for o, c, v in self.f)]
        op, row = self.op
        if op == "update":
            [r.update(row) for r in hit]
        elif op == "delete":
            rows[:] = [r for r in rows if r not in hit]
        elif op in ("insert", "upsert"):
            if op == "upsert":
                rows[:] = [r for r in rows if (r["month"], r["user_email"]) != (row["month"], row["user_email"])]
            rows.append({"id": len(rows) + 1, **row})
            hit = rows[-1:]
        return type("R", (), {"data": [dict(r) for r in (hit[self.span[0]: self.span[1] + 1] if self.span else hit)]})


class DB:
    def __init__(self): self.tables, self.calls = {}, []
    def table(self, name): return Query(self, name)

    def rpc(self, name, args):
        self.calls.append(args)
        self.tables["payroll_runs"] = [{"month": args["p_month"], "status": "locked"}]
        self.tables["salary_slips"] = [{"id": i, "month": args["p_month"], "from_run": True, **s} for i, s in enumerate(args["p_slips"])]
        return type("X", (), {"execute": lambda s: None})()


def boss(*flags):
    return {"email": "boss@x.in", "full_name": "Boss", "role": "Super Admin", "restrictions": {f: {"by_email": "z"} for f in flags}}


@pytest.fixture()
def api(monkeypatch):
    db = DB()
    db.tables.update(users=[dict(RAVI)], attendance=month_of(), salary_advances=[adv(1, 6000, monthly_amount=2000)])
    sd = payroll_run_router.supabase_data
    monkeypatch.setattr(sd, "client", db, raising=False)
    monkeypatch.setattr(sd, "get_all_users", lambda: db.tables["users"], raising=False)
    monkeypatch.setattr(sd, "get_user_by_email", lambda e: next((u for u in db.tables["users"] if u["email"] == e), None), raising=False)
    who = {"user": boss()}
    for mod in (attendance, payroll_router):
        monkeypatch.setattr(mod, "_current_user", lambda request: who["user"])
    clock = {"today": END}
    monkeypatch.setattr(payroll_run_router, "_today_ist", lambda: clock["today"])
    app = FastAPI()
    for mod in (attendance, payroll_router, payroll_run_router):
        app.include_router(mod.router)
    c = TestClient(app)
    c.db, c.as_user, c.on = db, lambda u: who.update(user=u), lambda d: clock.update(today=d)
    return c


RUN = "/api/payroll/runs/2026-12"


class TestRun:
    def test_only_unrestricted_super_admins(self, api):
        for person in (boss("hide_payroll"), {**boss(), "role": "Manager"}, {**boss(), "role": "Counselor"}):
            api.as_user(person)
            assert api.get(RUN).status_code == 403
            assert api.put(f"{RUN}/people", json={"user_email": "Ravi@x.in"}).status_code == 403
            for action in ("lock", "reopen", "paid", "unpaid"):
                body = {"net_salary": 1, "paid_on": "2026-12-31", "method": "UPI"}
                assert api.post(f"{RUN}/{action}", json=body).status_code == 403, action

    def test_lock_pay_and_back(self, api):
        v = api.get(RUN).json()
        assert v["status"] == "open" and v["blockers"] == [] and v["totals"]["net_salary"] == 29000
        locked = api.post(f"{RUN}/lock", json={"net_salary": 29000})
        assert locked.status_code == 200 and locked.json()["status"] == "locked"
        sent = api.db.calls[0]
        assert sent["p_recoveries"] == [{"advance_id": 1, "amount": 2000}] and sent["p_leaves"][0]["closing"] == 1
        assert api.post(f"{RUN}/lock", json={"net_salary": 29000}).status_code == 409
        assert api.put(f"{RUN}/people", json={"user_email": "Ravi@x.in", "allowance": 5}).status_code == 409
        assert api.post(f"{RUN}/paid", json={"paid_on": "2027-01-05", "method": "UPI"}).status_code == 422
        assert api.post(f"{RUN}/paid", json={"paid_on": "2026-12-31", "method": "UPI"}).json()["status"] == "paid"
        assert api.post(f"{RUN}/reopen").status_code == 409
        assert api.post(f"{RUN}/unpaid").json()["status"] == "locked"
        assert api.post(f"{RUN}/reopen").json()["status"] == "open"

    def test_nothing_is_saved_when_the_figures_moved(self, api):
        assert api.post(f"{RUN}/lock", json={"net_salary": 31000}).status_code == 409 and api.db.calls == []

    def test_not_before_the_last_day(self, api):
        api.on(date(2026, 12, 30))
        assert "31/12/2026" in api.get(RUN).json()["blockers"][0]
        assert api.post(f"{RUN}/lock", json={"net_salary": 29000}).status_code == 409

    def test_people_with_problems_and_hand_made_slips_stop_it(self, api):
        api.db.tables["attendance"] = []
        api.db.tables["salary_slips"] = [{"id": 1, "month": M, "user_name": "Ravi", "from_run": False}]
        assert len(api.get(RUN).json()["blockers"]) == 2
        api.put(f"{RUN}/people", json={"user_email": "Ravi@x.in", "full_attendance": True})
        assert len(api.get(RUN).json()["blockers"]) == 1

    def test_the_month_before_comes_first_and_later_ones_hold_it_shut(self, api):
        api.on(date(2027, 1, 31))
        assert any("2026-12 first" in b for b in api.get("/api/payroll/runs/2027-01").json()["blockers"])
        api.db.tables["payroll_runs"] = [{"month": M, "status": "locked"}, {"month": "2027-01", "status": "locked"}]
        assert api.post(f"{RUN}/reopen").status_code == 409

    def test_old_months_are_read_only(self, api):
        api.db.tables["salary_slips"] = [{"id": 1, "month": "2026-11", "user_name": "Ravi", "net_salary": 5, "from_run": False}]
        v = api.get("/api/payroll/runs/2026-11").json()
        assert v["status"] == "old" and v["totals"]["net_salary"] == 5
        assert api.post("/api/payroll/runs/2026-11/lock", json={"net_salary": 5}).status_code == 409
        assert api.get("/api/payroll/runs/nonsense").status_code == 422

    def test_audit_names_no_amounts(self, api):
        api.put(f"{RUN}/people", json={"user_email": "Ravi@x.in", "allowance": 4321})
        text = " ".join(a["description"] for a in api.db.tables["activities"])
        assert "Ravi" in text and "4321" not in text


class TestLockedMonthProtection:
    @pytest.fixture(autouse=True)
    def _locked(self, api):
        api.db.tables["payroll_runs"] = [{"month": M, "status": "locked"}]

    def mark(self, api, day):
        return api.put("/api/attendance/admin-mark", json={"user_email": "ravi@x.in", "user_name": "Ravi", "date": day, "status": "absent"})

    def test_attendance_and_festivals_are_frozen(self, api):
        api.db.tables["attendance_festivals"] = [{"id": 1, "date": "2026-12-25"}]
        assert self.mark(api, "2026-12-02").status_code == 409
        assert api.post("/api/attendance/festivals", json={"date": "2026-12-25", "name": "X"}).status_code == 409
        assert api.delete("/api/attendance/festivals/1").status_code == 409
        assert self.mark(api, "2027-01-02").status_code == 200

    def test_its_slips_and_used_advances_cannot_be_deleted(self, api):
        api.db.tables["salary_slips"] = [{"id": 1, "month": M, "from_run": True}, {"id": 2, "month": "2026-11", "from_run": False}]
        api.db.tables["advance_recoveries"] = [{"id": 1, "advance_id": 1, "month": M, "amount": 2000}]
        assert api.delete("/api/attendance/salary-slips/1").status_code == 409
        assert api.delete("/api/attendance/salary-slips/2").status_code == 200
        assert api.delete("/api/attendance/advances/1").status_code == 409
        assert api.get("/api/attendance/advances").json()[0]["balance"] == 4000


def test_marking_keeps_the_real_times_and_says_who(api):
    api.db.tables["attendance"] = [rec(1, "late", "07:00", "15:00", id=9)]
    api.put("/api/attendance/admin-mark", json={"user_email": "ravi@x.in", "user_name": "Ravi", "date": "2026-12-01", "status": "present",
                                                "check_in_at": None, "check_out_at": None})
    r = api.db.tables["attendance"][0]
    assert r["status"] == "present" and r["check_in_at"] and r["marked_by"] == "boss@x.in"


def test_salaries_are_not_in_the_staff_list():
    assert "monthly_salary" not in rbac.sanitize_user({"id": 1, "monthly_salary": 5})
