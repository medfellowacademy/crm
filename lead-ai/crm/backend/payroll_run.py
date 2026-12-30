"""One month's payroll, worked out for everybody at once. Pure functions; payroll_run_router.py loads and saves.

Company rules:
  * one day's pay = monthly salary / days in the calendar month; Sundays and festivals are paid
  * one paid leave a month; every further absence is loss of pay
  * worked 4 hours or less = half a day; coming late never cuts pay
  * unused leave carries over up to 3 days, anything above is paid out
  * incentives are paid separately and never go on a salary slip
"""

from datetime import date, datetime, timedelta

import payroll

FIRST_MONTH = "2026-12"        # earlier months were made slip by slip and stay exactly as they are
HALF_DAY_MINUTES = 4 * 60
LEAVE_PER_MONTH = 1.0
MAX_CARRY = 3.0
LATE = ("late", "late_and_left_early")
LEFT_EARLY = ("left_early", "late_and_left_early")


def key(email) -> str:
    return str(email or "").strip().lower()


def _when(v):
    return datetime.fromisoformat(str(v).replace("Z", "+00:00")) if v else None


def is_half_day(rec: dict) -> bool:
    """A day marked by hand is what the admin said; otherwise it is the hours between check-in and check-out."""
    if rec.get("status") == "half_day":
        return True
    if rec.get("marked_by") or rec.get("status") == "absent":
        return False
    start, end = _when(rec.get("check_in_at")), _when(rec.get("check_out_at"))
    return bool(start and end) and (end - start).total_seconds() / 60 <= HALF_DAY_MINUTES


def month_days(month: str) -> list:
    first = date.fromisoformat(f"{month}-01")
    return [first + timedelta(days=i) for i in range(payroll.days_in_month(month))]


def previous_month(month: str) -> str:
    return (date.fromisoformat(f"{month}-01") - timedelta(days=1)).isoformat()[:7]


def count_days(month: str, records: list, festivals: set, today: date, joined: date = None) -> dict:
    """Absent, half, late days... A day that has not finished is never counted as absent."""
    by_date = {str(r["date"])[:10]: r for r in records}
    out = {"days_present": 0, "days_late": 0, "days_left_early": 0, "half_days": 0, "full_absent": 0,
           "paid_festival_days": 0, "days_not_employed": 0, "no_check_out": 0, "came": 0, "absent_dates": []}
    for d in month_days(month):
        if joined and d < joined:
            out["days_not_employed"] += 1
            continue
        if d.isoformat() in festivals:
            out["paid_festival_days"] += 1
            continue
        if d.weekday() == 6:
            continue
        rec = by_date.get(d.isoformat())
        if not rec or rec.get("status") == "absent":
            if d < today or (rec and d == today):
                out["full_absent"] += 1
                out["absent_dates"].append(d.isoformat())
            continue
        status = rec.get("status")
        out["came"] += 1
        out["days_late"] += status in LATE
        out["days_left_early"] += status in LEFT_EARLY
        out["days_present"] += status == "present"
        out["half_days"] += is_half_day(rec)
        out["no_check_out"] += bool(rec.get("check_in_at") and not rec.get("check_out_at") and not rec.get("marked_by") and d < today)
    out["days_absent"] = out["full_absent"] + out["half_days"] * 0.5
    return out


def advance_balance(adv: dict, recoveries: list, month: str = None) -> float:
    """What is still to be recovered. `month`'s own recovery is left out, so a reopened month works out the same again."""
    taken = [r for r in recoveries if r["advance_id"] == adv["id"]]
    if adv.get("status") == "deducted" and not taken:
        return 0.0                                  # settled on an old slip
    return max(0.0, round(payroll._num(adv.get("amount")) - sum(payroll._num(r["amount"]) for r in taken if r["month"] != month), 2))


def due_advances(advances: list, recoveries: list, month: str) -> list:
    """This month's planned instalment of each open advance, oldest first."""
    out = []
    for a in sorted(advances, key=lambda a: (str(a.get("given_date") or ""), a["id"])):
        left = advance_balance(a, recoveries, month)
        if left <= 0:
            continue
        starts = a.get("deduct_month")
        given_later = str(a.get("given_date") or "")[:7] > month
        waiting = given_later or bool(starts and starts > month)
        part = payroll._num(a.get("monthly_amount"))
        out.append({"advance_id": a["id"], "left": left, "planned": 0.0 if waiting else min(left, part) if part > 0 else left})
    return out


def split_advance(due: list, total: float) -> list:
    """Spread the amount taken over the advances: planned instalments first, then any extra, oldest first."""
    remaining, got = round(total, 2), {}
    for field in ("planned", "left"):
        for d in due:
            take = round(min(remaining, d[field] - got.get(d["advance_id"], 0)), 2)
            if take > 0:
                got[d["advance_id"]] = round(got.get(d["advance_id"], 0) + take, 2)
                remaining = round(remaining - take, 2)
    return [{"advance_id": k, "amount": v} for k, v in got.items()]


def person_row(user: dict, month: str, records: list, festivals: set, today: date, advances: list, recoveries: list,
               opening: float, adj: dict = None) -> dict:
    adj = adj or {}
    joined = _when(user.get("date_of_joining"))
    joined = joined.date() if joined else None
    gross = payroll._num(user.get("monthly_salary"))
    full = bool(adj.get("full_attendance"))
    days = count_days(month, records, festivals, today, joined)
    recorded = days["came"]
    if full:
        days.update({"days_absent": 0, "full_absent": 0, "half_days": 0, "absent_dates": [], "no_check_out": 0})

    used = min(LEAVE_PER_MONTH, days["days_absent"], opening + LEAVE_PER_MONTH)
    raw = opening + LEAVE_PER_MONTH - used
    closing, payout_days = min(raw, MAX_CARRY), max(0.0, raw - MAX_CARRY)
    allowance, reimbursement = payroll._num(adj.get("allowance")), payroll._num(adj.get("reimbursement"))

    def slip(advance):
        return payroll.compute_slip(gross, month, days["days_absent"], leaves_used=used, advance=advance, leave_payout_days=payout_days,
                                    days_not_employed=days["days_not_employed"], allowance=allowance, reimbursement=reimbursement)

    due = due_advances(advances, recoveries, month)
    planned = round(sum(d["planned"] for d in due), 2)
    owed = round(sum(d["left"] for d in due), 2)
    asked = planned if adj.get("advance_deduction") is None else payroll._num(adj["advance_deduction"])
    payable = slip(0)["net_salary"]
    advance = round(min(asked, owed, payable), 2)
    calc = slip(advance)

    skip = bool(adj.get("skip"))
    stop, warn = [], []
    if not skip:
        if gross <= 0:
            stop.append("No monthly salary saved")
        if joined and joined.isoformat()[:7] > month:
            stop.append("Joined after this month: leave them out")
        elif not recorded and not full:
            stop.append("No attendance at all: mark it, choose full attendance, or leave them out")
        if days["no_check_out"]:
            warn.append(f"{days['no_check_out']} missing check-out, paid as full days")
        first = min((str(r["date"])[:10] for r in records if r.get("status") != "absent"), default="")
        if not joined and not full and first and days["absent_dates"] and sum(d < first for d in days["absent_dates"]) >= 3:
            warn.append(f"First attendance is {first[8:10]}/{first[5:7]} and there is no joining date")
        last = max((str(r["date"])[:10] for r in records if r.get("status") != "absent"), default="")
        if not full and last and sum(d > last for d in days["absent_dates"]) >= 5:
            warn.append(f"Not seen since {last[8:10]}/{last[5:7]}: if they left, Sundays after that are still being paid")
        if asked > advance:
            warn.append(f"Advance limited to {advance:,.0f} of {asked:,.0f}")
        if advance and advance >= payable:
            warn.append("The advance takes the whole salary")
        if payout_days:
            warn.append(f"{payout_days:g} unused leave paid out (over the limit of 3)")
        if user.get("is_active") is False:
            warn.append("Account is inactive: check the last working day")
    return {
        "user_id": user.get("id"), "user_email": user["email"], "user_name": user.get("full_name") or user["email"],
        "skip": skip, "full_attendance": full, "note": adj.get("note"), "gross_salary": gross, **days, **calc,
        "advance_planned": planned, "advance_owed": owed, "advance_set": adj.get("advance_deduction") is not None,
        "leave_opening": opening, "leaves_used": used, "leave_closing": closing, "leave_payout_days": payout_days,
        "recoveries": split_advance(due, advance), "stop": stop, "warn": warn,
    }


def build(month: str, today: date, users: list, attendance: list, festivals: list, advances: list, recoveries: list,
          leaves: list, adjustments: list) -> list:
    def group(rows):
        out = {}
        for r in rows:
            out.setdefault(key(r.get("user_email")), []).append(r)
        return out

    att, adv, adj = group(attendance), group(advances), {key(a["user_email"]): a for a in adjustments}
    # leave carries over from the last month that was recorded, even when a month in between was missed
    opening = {}
    for r in sorted(leaves, key=lambda r: r["month"]):
        if r["month"] < month:
            opening[key(r["user_email"])] = payroll._num(r.get("closing_balance"))
    fest = {str(f["date"])[:10] for f in festivals}
    rows = [person_row(u, month, att.get(key(u["email"]), []), fest, today, adv.get(key(u["email"]), []), recoveries,
                       opening.get(key(u["email"]), 0.0), adj.get(key(u["email"])))
            for u in users if u.get("email") and (u.get("is_active") is not False or att.get(key(u["email"])))]
    return sorted(rows, key=lambda r: (r["skip"], not r["stop"], r["user_name"].casefold()))


def totals(rows: list) -> dict:
    on = [r for r in rows if not r.get("skip")]
    t = {k: round(sum(payroll._num(r.get(k)) for r in on), 2)
         for k in ("gross_salary", "absent_deduction", "advance_deduction", "allowance", "reimbursement", "leave_payout_amt", "net_salary")}
    return {"people": len(on), **t}
