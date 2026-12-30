"""The month's payroll: check, review, lock, paid. Rules are in payroll_run.py.

  GET  /api/payroll/runs/{month}                  everybody's pay for the month, with what needs fixing
  PUT  /api/payroll/runs/{month}/people           one person's settings for the month
  POST /api/payroll/runs/{month}/lock             make every slip in one go and freeze the month
  POST /api/payroll/runs/{month}/reopen           locked -> open again, to correct something
  POST /api/payroll/runs/{month}/paid | /unpaid   record (or undo) that salaries were paid

Super Admins only, and not the ones another Super Admin has restricted from payroll.
"""

from datetime import date, datetime
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

import payroll_run as pr
import sales_targets as st
from attendance import _today_ist
from logger_config import logger
from payroll_router import _admin, _audit
from supabase_data_layer import supabase_data

router = APIRouter(prefix="/api/payroll/runs", tags=["payroll"])
PAGE = 1000


def _all(table: str, order: str = "id", **filters) -> list:
    """Every matching row (the database hands out at most 1000 at a time)."""
    out = []
    while True:
        q = supabase_data.client.table(table).select("*")
        for name, (op, value) in filters.items():
            q = getattr(q, op)(name, value)
        page = q.order(order).range(len(out), len(out) + PAGE - 1).execute().data or []
        out += page
        if len(page) < PAGE:
            return out


def _month(month: str) -> str:
    if not st.valid_month(month):
        raise HTTPException(status_code=422, detail="month must be YYYY-MM")
    return month


def _run(month: str) -> dict:
    try:
        rows = supabase_data.client.table("payroll_runs").select("*").eq("month", month).limit(1).execute().data
    except Exception as e:
        logger.error(f"payroll_runs unavailable: {e}")
        raise HTTPException(status_code=503, detail="Payroll needs the database update 20261230_payroll_runs.sql first")
    return rows[0] if rows else {"month": month, "status": "open"}


def _rows(month: str) -> list:
    days = pr.month_days(month)
    first, last = days[0].isoformat(), days[-1].isoformat()
    client = supabase_data.client
    span = lambda table: client.table(table).select("*").gte("date", first).lte("date", last)  # noqa: E731
    attendance = []
    while True:
        page = span("attendance").order("id").range(len(attendance), len(attendance) + PAGE - 1).execute().data or []
        attendance += page
        if len(page) < PAGE:
            break
    return pr.build(
        month, _today_ist(), supabase_data.get_all_users() or [], attendance, span("attendance_festivals").execute().data or [],
        _all("salary_advances"), _all("advance_recoveries"), _all("leave_balances", month=("lt", month)),
        _all("payroll_adjustments", order="user_email", month=("eq", month)))


def _slips(month: str) -> list:
    return sorted(_all("salary_slips", month=("eq", month)), key=lambda s: str(s.get("user_name") or "").casefold())


def _blockers(month: str, rows: list, by_hand: list) -> list:
    out = []
    last = pr.month_days(month)[-1]
    if _today_ist() < last:
        out.append(f"The month can be locked from {last:%d/%m/%Y}, so that no day is missed")
    stuck = sum(bool(r["stop"]) for r in rows)
    if stuck:
        out.append(f"{stuck} {'person needs' if stuck == 1 else 'people need'} attention first")
    if not any(not r["skip"] for r in rows):
        out.append("Nobody is on this month's payroll")
    if by_hand:
        out.append(f"{len(by_hand)} slip(s) were already made by hand for this month: delete them in Salary Slips first")
    before = pr.previous_month(month)
    if before >= pr.FIRST_MONTH and _run(before)["status"] == "open":
        out.append(f"Lock {before} first")
    return out


def _view(month: str) -> dict:
    run = _run(month)
    if month < pr.FIRST_MONTH or run["status"] != "open":
        slips = _slips(month)
        return {**run, "status": run["status"] if month >= pr.FIRST_MONTH else "old", "rows": slips,
                "totals": pr.totals(slips), "blockers": []}
    rows = _rows(month)
    return {**run, "rows": rows, "totals": pr.totals(rows), "blockers": _blockers(month, rows, [s for s in _slips(month) if not s.get("from_run")])}


def _open_month(month: str) -> None:
    if _month(month) < pr.FIRST_MONTH:
        raise HTTPException(status_code=409, detail="This month was made slip by slip and is kept as it is")
    if _run(month)["status"] != "open":
        raise HTTPException(status_code=409, detail="This month is locked. Reopen it to change anything.")


@router.get("/{month}")
def get_run(month: str, request: Request):
    _admin(request)
    return _view(_month(month))


class PersonBody(BaseModel):
    user_email: str = Field(max_length=200)
    skip: bool = False
    full_attendance: bool = False
    advance_deduction: Optional[float] = Field(None, ge=0, le=10_000_000)
    allowance: float = Field(0, ge=0, le=10_000_000)
    reimbursement: float = Field(0, ge=0, le=10_000_000)
    note: Optional[str] = Field(None, max_length=300)


@router.put("/{month}/people")
def set_person(month: str, body: PersonBody, request: Request):
    actor = _admin(request)
    _open_month(month)
    user = supabase_data.get_user_by_email(body.user_email)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    row = {**body.model_dump(), "note": (body.note or "").strip() or None, "month": month,
           "updated_by": actor["email"], "updated_at": datetime.utcnow().isoformat()}
    supabase_data.client.table("payroll_adjustments").upsert(row, on_conflict="month,user_email").execute()
    _audit(actor, f"changed the {month} payroll settings of {user.get('full_name') or body.user_email}")
    return _view(month)


class LockBody(BaseModel):
    net_salary: float      # the total on the screen: if anything moved since, nothing is saved


LOCK_ERRORS = {
    "PAYROLL_NOT_OPEN": "Somebody already locked this month",
    "PAYROLL_SLIPS_EXIST": "Slips were already made by hand for this month",
    "PAYROLL_ADVANCE_OVER": "An advance changed while locking. Check the figures and try again.",
}


@router.post("/{month}/lock")
def lock(month: str, body: LockBody, request: Request):
    actor = _admin(request)
    _open_month(month)
    view = _view(month)
    if view["blockers"]:
        raise HTTPException(status_code=409, detail="; ".join(view["blockers"]))
    if abs(view["totals"]["net_salary"] - body.net_salary) > 0.01:
        raise HTTPException(status_code=409, detail="The figures changed since you opened this page. Refresh and review them again.")
    rows = [r for r in view["rows"] if not r["skip"]]
    try:
        supabase_data.client.rpc("payroll_lock", {
            "p_month": month, "p_by": actor["email"],
            "p_slips": [{**r, "notes": r["note"]} for r in rows],
            "p_leaves": [{"user_email": r["user_email"], "user_name": r["user_name"], "opening": r["leave_opening"], "used": r["leaves_used"],
                          "closing": r["leave_closing"], "payout_days": r["leave_payout_days"], "payout_amount": r["leave_payout_amt"]} for r in rows],
            "p_recoveries": [x for r in rows for x in r["recoveries"]],
        }).execute()
    except Exception as e:
        logger.error(f"payroll lock {month} failed: {e}")
        known = next((text for code, text in LOCK_ERRORS.items() if code in str(e)), None)
        raise HTTPException(status_code=409 if known else 500, detail=known or "Could not lock the month. Nothing was saved.")
    _audit(actor, f"locked {month} for {len(rows)} people")
    return _view(month)


def _move(month: str, was: str, change: dict) -> None:
    done = supabase_data.client.table("payroll_runs").update(change).eq("month", _month(month)).eq("status", was).execute().data
    if not done:
        raise HTTPException(status_code=409, detail=f"This month is not {was}")


@router.post("/{month}/reopen")
def reopen(month: str, request: Request):
    actor = _admin(request)
    _run(_month(month))
    if [r for r in _all("payroll_runs", order="month", month=("gt", month)) if r["status"] != "open"]:
        raise HTTPException(status_code=409, detail="A later month is already locked. Reopen that one first.")
    _move(month, "locked", {"status": "open"})
    _audit(actor, f"reopened {month}")
    return _view(month)


class PaidBody(BaseModel):
    paid_on: date
    method: Literal["Bank transfer", "UPI", "Cash", "Cheque", "Mixed"]


@router.post("/{month}/paid")
def paid(month: str, body: PaidBody, request: Request):
    actor = _admin(request)
    if body.paid_on > _today_ist():
        raise HTTPException(status_code=422, detail="The payment date is in the future")
    _move(month, "locked", {"status": "paid", "paid_on": body.paid_on.isoformat(), "paid_method": body.method, "paid_by": actor["email"]})
    _audit(actor, f"marked {month} as paid")
    return _view(month)


@router.post("/{month}/unpaid")
def unpaid(month: str, request: Request):
    actor = _admin(request)
    _move(month, "paid", {"status": "locked", "paid_on": None, "paid_method": None, "paid_by": None})
    _audit(actor, f"undid the paid mark of {month}")
    return _view(month)
