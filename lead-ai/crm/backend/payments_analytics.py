"""
Payments / collections analytics for enrolled leads (pure, unit-tested; the
router `payments_router.py` does the Supabase I/O and RBAC scoping).

Data model (as stored on `leads`):
  actual_revenue         total course fee
  registration_fees      amount collected up front
  registration_payments  [{date, amount}]            dated registration payments
  emi_details            [{date, amount, status, paid_date?, method?}]
                         `date` is the DUE date; status 'paid' | 'pending' | 'overdue'

`financeFor` in the frontend (utils/finance.js) and `finance_for` here use the
same rules so numbers agree: collected = registration_fees + paid EMIs; an EMI
is overdue when unpaid and its due date has passed.
"""

import json
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Optional

_AGING = [("1-7 days", 1, 7), ("8-30 days", 8, 30), ("31-60 days", 31, 60), ("60+ days", 61, 10**6)]


def _parse(val, fallback):
    if not val:
        return fallback
    if isinstance(val, list):
        return val
    try:
        return json.loads(val)
    except (TypeError, ValueError):
        return fallback


def _day(value) -> Optional[str]:
    s = str(value or "")[:10]
    return s if len(s) == 10 and s[4] == "-" and s[7] == "-" else None


def _to_date(value) -> Optional[date]:
    d = _day(value)
    try:
        return date.fromisoformat(d) if d else None
    except ValueError:
        return None


def _num(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def paid_amount(emi: dict) -> float:
    """What was actually received for an EMI: `paid_amount` when recorded
    (it can differ from the scheduled `amount`), else the scheduled amount."""
    pa = emi.get("paid_amount")
    return _num(pa) if pa is not None and pa != "" else _num(emi.get("amount"))


def instalment_label(emis: list, index: int) -> str:
    """'Registration balance' for the part of the registration still to come, else
    'EMI n' numbered among the EMIs only (mirrors the screens)."""
    if emis[index].get("kind") == "registration":
        return "Registration balance"
    return f"EMI {sum(1 for e in emis[:index + 1] if e.get('kind') != 'registration')}"


def emis_of(lead: dict) -> list:
    return [e for e in _parse(lead.get("emi_details"), []) if isinstance(e, dict)]


def _enroll_day(lead: dict) -> Optional[str]:
    return _day(lead.get("enroll_date") or lead.get("enrolled_at"))


def is_open(emi: dict) -> bool:
    """Still to be collected: not paid and not cancelled (a drop cancels the rest)."""
    return emi.get("status") not in ("paid", "cancelled")


def is_overdue(emi: dict, today: date) -> bool:
    due = _to_date(emi.get("date"))
    return is_open(emi) and due is not None and due < today


def finance_for(lead: dict, today: date) -> dict:
    total = _num(lead.get("actual_revenue"))
    reg = _num(lead.get("registration_fees"))
    emis = emis_of(lead)
    emi_paid = sum(paid_amount(e) for e in emis if e.get("status") == "paid")
    overdue = sum(_num(e.get("amount")) for e in emis if is_overdue(e, today))
    collected = reg + emi_paid
    balance = max(0.0, total - collected)
    # Instalments still to come (pending / overdue, not cancelled), and whatever part of
    # the fee is in NO instalment at all: that part has no due date, so nothing ever
    # chases it. Both are needed for "remaining to collect" to be honest.
    scheduled_pending = sum(_num(e.get("amount")) for e in emis if is_open(e))
    unscheduled = max(0.0, total - collected - scheduled_pending) if total > 0 else 0.0
    over_scheduled = max(0.0, collected + scheduled_pending - total) if total > 0 else 0.0
    if total > 0 and balance <= 0:
        status = "paid"
    elif overdue > 0:
        status = "overdue"
    elif collected > 0:
        status = "partial"
    else:
        status = "not_started"
    return {"total": total, "reg": reg, "emi_paid": emi_paid, "collected": collected,
            "balance": balance, "overdue": overdue, "status": status,
            "scheduled_pending": round(scheduled_pending, 2), "unscheduled": round(unscheduled, 2),
            "over_scheduled": round(over_scheduled, 2)}


def in_period(lead: dict, date_from: Optional[str], date_to: Optional[str]) -> bool:
    """Whether the lead ENROLLED within [date_from, date_to] (calendar days).
    Never uses updated_at — that moves on every edit."""
    date_from, date_to = _day(date_from), _day(date_to)
    if not date_from and not date_to:
        return True
    d = _enroll_day(lead)
    if not d:
        return False
    return (not date_from or d >= date_from) and (not date_to or d <= date_to)


def payment_events(lead: dict) -> list:
    """Every collection with a date: [{date, amount, kind, approx}]. `approx`
    marks a date that is inferred (registration with no dated payment -> the
    enrollment day; an EMI marked paid with no paid_date -> its due date)."""
    events = []
    reg_payments = [p for p in _parse(lead.get("registration_payments"), []) if isinstance(p, dict)]
    # Every entry counts. One saved without a date is put on the enrollment day; dropping it
    # would make the money vanish from the month totals as soon as a dated entry is added.
    for p in reg_payments:
        day, amount = _day(p.get("date")), _num(p.get("amount"))
        when = day or _enroll_day(lead)
        if when and amount > 0:
            events.append({"date": when, "amount": amount, "kind": "registration", "approx": not day})
    if not any(_num(p.get("amount")) > 0 for p in reg_payments) \
            and _num(lead.get("registration_fees")) > 0 and _enroll_day(lead):
        events.append({"date": _enroll_day(lead), "amount": _num(lead.get("registration_fees")),
                       "kind": "registration", "approx": True})
    for e in emis_of(lead):
        if e.get("status") == "paid" and paid_amount(e) > 0:
            paid_day = _day(e.get("paid_date"))
            due_day = _day(e.get("date"))
            when = paid_day or due_day
            if when:
                events.append({"date": when, "amount": paid_amount(e), "kind": "emi", "approx": not paid_day})
    return events


def _month(day: str) -> str:
    return day[:7]


def _shift_month(ym: str, delta: int) -> str:
    y, m = int(ym[:4]), int(ym[5:7])
    idx = y * 12 + (m - 1) + delta
    return f"{idx // 12:04d}-{idx % 12 + 1:02d}"


def collections_by_month(leads: list, end_month: str, months: int = 12) -> list:
    """Per month: `collected` (money received, by payment date), `expected`
    (registration received + EMIs falling due that month), and how much of the
    collected figure is date-inferred (`approx_collected`)."""
    wanted = [_shift_month(end_month, -(months - 1) + i) for i in range(months)]
    collected, approx, expected = defaultdict(float), defaultdict(float), defaultdict(float)
    for lead in leads or []:
        for ev in payment_events(lead):
            m = _month(ev["date"])
            collected[m] += ev["amount"]
            if ev["approx"]:
                approx[m] += ev["amount"]
            if ev["kind"] == "registration":
                expected[m] += ev["amount"]
        for e in emis_of(lead):
            d = _day(e.get("date"))
            if d and e.get("status") != "cancelled":
                expected[_month(d)] += _num(e.get("amount"))
    return [{"month": m, "collected": round(collected[m], 2), "expected": round(expected[m], 2),
             "approx_collected": round(approx[m], 2)} for m in wanted]


def overdue_emis(leads: list, today: date) -> list:
    """Flat list of unpaid, past-due EMIs, most overdue first."""
    out = []
    for lead in leads or []:
        for i, e in enumerate(emis_of(lead)):
            if is_overdue(e, today):
                due = _to_date(e.get("date"))
                out.append({
                    "lead_id": lead.get("lead_id"), "lead_db_id": lead.get("id"),
                    "name": lead.get("full_name"), "phone": lead.get("phone"), "email": lead.get("email"),
                    "counselor": lead.get("assigned_to"), "course": lead.get("course_interested"),
                    "emi_index": i, "due_date": _day(e.get("date")), "amount": _num(e.get("amount")),
                    "kind": e.get("kind") or "emi", "label": instalment_label(emis_of(lead), i), "days_overdue": (today - due).days,
                })
    out.sort(key=lambda r: r["days_overdue"], reverse=True)
    return out


def aging_buckets(overdue: list) -> list:
    rows = [{"bucket": name, "count": 0, "amount": 0.0} for name, _, _ in _AGING]
    for o in overdue:
        for row, (_, lo, hi) in zip(rows, _AGING):
            if lo <= o["days_overdue"] <= hi:
                row["count"] += 1
                row["amount"] += o["amount"]
                break
    for r in rows:
        r["amount"] = round(r["amount"], 2)
    return rows


def due_soon(leads: list, today: date, days: int = 30) -> list:
    """Unpaid EMIs due from today through today+days, soonest first."""
    horizon = today + timedelta(days=days)
    out = []
    for lead in leads or []:
        for i, e in enumerate(emis_of(lead)):
            due = _to_date(e.get("date"))
            if is_open(e) and due and today <= due <= horizon:
                out.append({
                    "lead_id": lead.get("lead_id"), "name": lead.get("full_name"),
                    "phone": lead.get("phone"), "counselor": lead.get("assigned_to"),
                    "emi_index": i, "due_date": _day(e.get("date")), "amount": _num(e.get("amount")),
                    "kind": e.get("kind") or "emi", "label": instalment_label(emis_of(lead), i), "days_until": (due - today).days,
                })
    out.sort(key=lambda r: r["days_until"])
    return out


def by_counselor(leads: list, today: date) -> list:
    stats: dict = {}
    for lead in leads or []:
        name = (lead.get("assigned_to") or "Unassigned").strip() or "Unassigned"
        f = finance_for(lead, today)
        s = stats.setdefault(name, {"counselor": name, "enrolled": 0, "total": 0.0, "collected": 0.0,
                                    "balance": 0.0, "overdue": 0.0, "unscheduled": 0.0})
        s["enrolled"] += 1
        for k in ("total", "collected", "balance", "overdue", "unscheduled"):
            s[k] += f[k]
    rows = sorted(stats.values(), key=lambda r: r["collected"], reverse=True)
    for r in rows:
        for k in ("total", "collected", "balance", "overdue", "unscheduled"):
            r[k] = round(r[k], 2)
        r["collection_rate"] = round(r["collected"] / r["total"] * 100, 1) if r["total"] else 0.0
    return rows


def summary(leads: list, today: date) -> dict:
    fin = [finance_for(l, today) for l in leads or []]
    total = sum(f["total"] for f in fin)
    collected = sum(f["collected"] for f in fin)
    return {
        "enrolled": len(fin),
        "total": round(total, 2),
        "collected": round(collected, 2),
        "balance": round(sum(f["balance"] for f in fin), 2),
        "overdue": round(sum(f["overdue"] for f in fin), 2),
        "overdue_leads": sum(1 for f in fin if f["overdue"] > 0),
        "collection_rate": round(collected / total * 100, 1) if total else 0.0,
        "fully_paid": sum(1 for f in fin if f["status"] == "paid"),
        "scheduled_pending": round(sum(f["scheduled_pending"] for f in fin), 2),
        "unscheduled": round(sum(f["unscheduled"] for f in fin), 2),
        "unscheduled_leads": sum(1 for f in fin if f["unscheduled"] > 0.5),
        "over_scheduled": round(sum(f["over_scheduled"] for f in fin), 2),
        "over_scheduled_leads": sum(1 for f in fin if f["over_scheduled"] > 0.5),
    }


def data_quality(leads: list, today: Optional[date] = None) -> dict:
    today = today or today_ist()
    fin = [finance_for(l, today) for l in leads or []]
    return {
        "unscheduled_leads": sum(1 for f in fin if f["unscheduled"] > 0.5),
        "over_scheduled_leads": sum(1 for f in fin if f["over_scheduled"] > 0.5),
        "missing_fee": sum(1 for l in leads or [] if _num(l.get("actual_revenue")) <= 0),
        "undated_enrollments": sum(1 for l in leads or [] if not _enroll_day(l)),
        "approx_dated_collections": sum(1 for l in leads or [] for ev in payment_events(l) if ev["approx"]),
    }


def payments_changed(current: dict, seen: dict, new: dict) -> bool:
    """True when the stored payments differ from the ones the form was filled from. Payments that
    already equal what is being saved are fine: that is the same save arriving a second time."""
    fields = [f for f in ("registration_payments", "emi_details") if f in new and f in seen]

    def same(a, b):
        return (_parse(a, []) or []) == (_parse(b, []) or [])
    return (not all(same(current.get(f), seen[f]) for f in fields)
            and not all(same(current.get(f), new[f]) for f in fields))


def already_recorded(emis: list, index: int, paid_on: str, by: Optional[str], amount: Optional[float]) -> bool:
    """The same person recorded this same payment before (a repeated click, or a retry after the reply got lost)."""
    row = emis[index] if 0 <= index < len(emis) else {}
    return (row.get("status") == "paid" and row.get("paid_recorded_by") == by and _day(row.get("paid_date")) == _day(paid_on)
            and amount is not None and abs(paid_amount(row) - amount) < 0.01)


def mark_emi_paid(emis: list, index: int, paid_on: str, method: Optional[str], by: Optional[str],
                  amount: Optional[float] = None, remaining_due: Optional[str] = None) -> list:
    """New instalment list with `index` marked paid.

    * Paying LESS than scheduled is a partial payment: this instalment becomes the
      amount actually received, and the rest is added right after it as a new pending
      instalment (due `remaining_due`, default the original due date) so it keeps
      being tracked, chased and counted as owed instead of silently disappearing.
    * Paying MORE than scheduled records the extra on the instalment (`paid_amount`).
    Raises ValueError for a bad index, an already paid / cancelled instalment, a bad
    date, or a zero / negative amount (so a double click can't double-record)."""
    if not isinstance(index, int) or index < 0 or index >= len(emis):
        raise ValueError("Instalment not found")
    if emis[index].get("status") == "paid":
        raise ValueError("This instalment is already marked paid")
    if emis[index].get("status") == "cancelled":
        raise ValueError("This instalment was cancelled because the student dropped")
    if not _to_date(paid_on):
        raise ValueError("Invalid paid date")
    if amount is not None and _num(amount) <= 0:
        raise ValueError("The amount received must be more than zero")
    if remaining_due and not _to_date(remaining_due):
        raise ValueError("Invalid date for the remaining amount")

    scheduled = _num(emis[index].get("amount"))
    out = [dict(e) for e in emis]
    row = out[index]
    row.update({"status": "paid", "paid_date": _day(paid_on)})
    if method:
        row["method"] = method
    if by:
        row["paid_recorded_by"] = by

    received = scheduled if amount is None else _num(amount)
    if received < scheduled - 0.005:
        row["amount"] = round(received, 2)                      # this instalment is exactly what came in
        rest = {k: v for k, v in emis[index].items()
                if k not in ("paid_date", "paid_amount", "method", "paid_recorded_by")}
        rest.update({"amount": round(scheduled - received, 2), "status": "pending", "split_from_partial": True})
        if remaining_due:
            rest["date"] = _day(remaining_due)
        out.insert(index + 1, rest)
    elif received > scheduled + 0.005:
        row["paid_amount"] = round(received, 2)
    return out


def emi_notifications(leads: list, today: date) -> list:
    """One notification per lead with overdue EMIs, and one per lead with an EMI
    due in the next 7 days (id-able by the lead's db id)."""
    notes = []
    for lead in leads or []:
        emis = emis_of(lead)
        od = [e for e in emis if is_overdue(e, today)]
        if od:
            oldest = max((today - _to_date(e["date"])).days for e in od)
            notes.append({"kind": "emi_overdue", "lead": lead, "count": len(od),
                          "amount": sum(_num(e.get("amount")) for e in od), "days": oldest})
        soon = [e for e in emis if is_open(e) and _to_date(e.get("date"))
                and today <= _to_date(e["date"]) <= today + timedelta(days=7)]
        if soon:
            first = min((_to_date(e["date"]) - today).days for e in soon)
            notes.append({"kind": "emi_due", "lead": lead, "count": len(soon),
                          "amount": sum(_num(e.get("amount")) for e in soon), "days": first})
    return notes


def _emi_status(emi: dict, today: date) -> str:
    if emi.get("status") == "paid":
        return "paid"
    return "overdue" if is_overdue(emi, today) else "pending"


def emi_rows(leads: list, month: str, today: date) -> list:
    """Every EMI scheduled (due) in `month`: scheduled value vs what was actually
    received, status, and payment details. Soonest due first.
    A registration balance is not an EMI, so it is not listed or counted here (it shows under
    Overdue as "registration pending"). Numbering and indexes still refer to the full schedule."""
    out = []
    for lead in leads or []:
        for i, e in enumerate(emis_of(lead)):
            d = _day(e.get("date"))
            if not d or _month(d) != month or e.get("status") == "cancelled" or e.get("kind") == "registration":
                continue
            status = _emi_status(e, today)
            out.append({
                "lead_id": lead.get("lead_id"), "name": lead.get("full_name"), "phone": lead.get("phone"),
                "email": lead.get("email"),
                "counselor": lead.get("assigned_to"), "course": lead.get("course_interested"),
                "emi_index": i, "emi_count": len(emis_of(lead)), "due_date": d, "kind": e.get("kind") or "emi", "label": instalment_label(emis_of(lead), i),
                "scheduled": _num(e.get("amount")),
                "received": paid_amount(e) if status == "paid" else 0.0,
                "status": status, "paid_date": _day(e.get("paid_date")), "method": e.get("method"),
            })
    out.sort(key=lambda r: (r["due_date"], r["name"] or ""))
    return out


def emi_month_summary(rows: list) -> dict:
    scheduled = sum(r["scheduled"] for r in rows)
    received = sum(r["received"] for r in rows)
    by = {k: [r for r in rows if r["status"] == k] for k in ("paid", "pending", "overdue")}
    return {
        "count": len(rows), "scheduled": round(scheduled, 2), "received": round(received, 2),
        "outstanding": round(sum(r["scheduled"] for r in rows if r["status"] != "paid"), 2),
        "shortfall": round(sum(max(0.0, r["scheduled"] - r["received"]) for r in by["paid"]), 2),
        "paid_count": len(by["paid"]), "pending_count": len(by["pending"]), "overdue_count": len(by["overdue"]),
        "overdue_amount": round(sum(r["scheduled"] for r in by["overdue"]), 2),
        "collection_rate": round(received / scheduled * 100, 1) if scheduled else 0.0,
    }


def emi_trend(leads: list, end_month: str, months: int = 12) -> list:
    """Per DUE month: scheduled EMI value vs actually received on those EMIs (registration balances excluded)."""
    wanted = [_shift_month(end_month, -(months - 1) + i) for i in range(months)]
    scheduled, received = defaultdict(float), defaultdict(float)
    for lead in leads or []:
        for e in emis_of(lead):
            d = _day(e.get("date"))
            if not d or e.get("status") == "cancelled" or e.get("kind") == "registration":
                continue
            m = _month(d)
            scheduled[m] += _num(e.get("amount"))
            if e.get("status") == "paid":
                received[m] += paid_amount(e)
    return [{"month": m, "scheduled": round(scheduled[m], 2), "received": round(received[m], 2),
             "rate": round(received[m] / scheduled[m] * 100, 1) if scheduled[m] else 0.0} for m in wanted]


def open_emi_summary(emis: list) -> dict:
    """The instalments a drop would cancel: how many, and their total value."""
    open_ = [e for e in emis if is_open(e)]
    return {"count": len(open_), "amount": round(sum(_num(e.get("amount")) for e in open_), 2)}


def drop_emis(emis: list, dropped_on: str) -> tuple:
    """(new_emis, cancelled_count, cancelled_amount): every unpaid instalment is
    kept on record but marked 'cancelled' so it stops counting as owed, overdue
    or scheduled. Paid instalments are untouched."""
    out, count, amount = [], 0, 0.0
    for e in emis:
        e = dict(e)
        if is_open(e):
            count += 1
            amount += _num(e.get("amount"))
            e.update({"status": "cancelled", "cancelled_on": _day(dropped_on), "cancelled_reason": "drop"})
        out.append(e)
    return out, count, round(amount, 2)


def restore_emis(emis: list) -> list:
    """Undo a drop: instalments cancelled BY the drop go back to pending."""
    out = []
    for e in emis:
        e = dict(e)
        if e.get("status") == "cancelled" and e.get("cancelled_reason") == "drop":
            e["status"] = "pending"
            for k in ("cancelled_on", "cancelled_reason"):
                e.pop(k, None)
        out.append(e)
    return out


def to_csv_rows(leads: list, today: date) -> list:
    """Header + one row per enrolled lead (used by tests; the page exports
    client-side from the same fields)."""
    rows = [["Lead ID", "Name", "Counselor", "Course", "Total fee", "Collected", "Balance", "Overdue", "Status"]]
    for l in leads or []:
        f = finance_for(l, today)
        rows.append([l.get("lead_id"), l.get("full_name"), l.get("assigned_to"), l.get("course_interested"),
                     f["total"], f["collected"], f["balance"], f["overdue"], f["status"]])
    return rows


def parse_day(value) -> Optional[date]:
    return _to_date(value)


def today_ist() -> date:
    from datetime import timezone
    return datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
