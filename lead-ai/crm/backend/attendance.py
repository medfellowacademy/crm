"""
Attendance tracking — geofenced check-in/check-out.

Office hours: 11:00 AM - 8:00 PM IST. Check-in/check-out is only accepted
when the requester's browser-reported GPS location is within OFFICE_RADIUS_M
of the office coordinates - this can't be spoofed from the server side, it
relies on the frontend actually reading the device's real location via the
browser Geolocation API.
"""

import math
import csv as _csv
import io as _io
from calendar import monthrange as _monthrange
from datetime import datetime, timedelta, timezone, date as date_cls
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from logger_config import logger
from auth import decode_access_token
from supabase_data_layer import supabase_data
import payroll_run
import visibility as vis

router = APIRouter(prefix="/api/attendance", tags=["attendance"])

# Who gets the full attendance view (everyone's records, team marking, salary
# slips, advances, festival management). Every other role can only ever see
# and act on their OWN attendance.
ADMIN_ROLES = ("Super Admin",)


def _is_admin(c: dict) -> bool:
    return c["role"] in ADMIN_ROLES


def _view_all(c: dict, flag: str) -> bool:
    """Everyone's records: an admin, unless a Super Admin restricted them."""
    return vis.view_all(_is_admin(c), c, flag)


def _deny_if_own_blocked(c: dict, flag: str) -> None:
    """A restricted non-admin loses even their own records in that area."""
    if vis.own_blocked(_is_admin(c), c, flag):
        raise HTTPException(status_code=403, detail="Your access to this has been restricted by an administrator")

# Office location (Hyderabad) and geofence radius. GPS drift indoors can
# easily be 50-100m, so this is deliberately generous rather than razor-thin.
OFFICE_LAT = 17.400958
OFFICE_LNG = 78.476823
OFFICE_RADIUS_M = 200

IST = timezone(timedelta(hours=5, minutes=30))
OFFICE_START_HOUR = 11  # 11:00 AM IST
CHECK_IN_GRACE_MINUTES = 10  # grace period before marking late
OFFICE_END_HOUR = 20    # 8:00 PM IST


def _haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance between two lat/lng points, in meters."""
    R = 6371000  # Earth radius in meters
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _current_user(request: Request) -> dict:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token_data = decode_access_token(auth_header.split(" ", 1)[1])
        if token_data and token_data.email:
            try:
                # raise_on_error: a transient DB blip must not read as "not
                # authenticated" (401 -> the frontend logs the user out).
                user = supabase_data.get_user_by_email(token_data.email, raise_on_error=True)
            except Exception as e:
                logger.warning("attendance _current_user DB lookup failed (transient): {}", e)
                raise HTTPException(status_code=503, detail="Service temporarily unavailable — please retry")
            if user:
                return {"email": token_data.email, "full_name": user.get("full_name") or token_data.email,
                        "role": token_data.role, "restrictions": vis.restrictions_of(user)}
    raise HTTPException(status_code=401, detail="Not authenticated")


def _today_ist() -> date_cls:
    return datetime.now(IST).date()


def _deny_if_payroll_locked(day: str) -> None:
    """Salaries of a locked month were worked out from its attendance, so that attendance can't change any more."""
    try:
        rows = supabase_data.client.table("payroll_runs").select("status").eq("month", str(day)[:7]).limit(1).execute().data or []
    except Exception as e:  # the payroll tables are not installed yet, so nothing can be locked
        logger.warning("payroll_runs unavailable: {}", e)
        return
    if rows and rows[0].get("status") in ("locked", "paid"):
        raise HTTPException(status_code=409, detail="Payroll for this month is locked. Reopen it on the Payroll page to change attendance.")


class LocationPayload(BaseModel):
    lat: float
    lng: float


def _get_today_record(user_email: str) -> Optional[dict]:
    resp = (
        supabase_data.client.table("attendance")
        .select("*")
        .eq("user_email", user_email)
        .eq("date", _today_ist().isoformat())
        .execute()
    )
    return resp.data[0] if resp.data else None


@router.post("/check-in")
async def check_in(payload: LocationPayload, request: Request):
    user = _current_user(request)
    distance = round(_haversine_m(payload.lat, payload.lng, OFFICE_LAT, OFFICE_LNG), 1)

    if distance > OFFICE_RADIUS_M:
        raise HTTPException(
            status_code=403,
            detail=f"You're {distance:.0f}m from the office — you must be within {OFFICE_RADIUS_M}m to check in."
        )

    existing = _get_today_record(user["email"])
    if existing and existing.get("check_in_at"):
        raise HTTPException(status_code=400, detail="You've already checked in today.")

    now_ist = datetime.now(IST)
    status = "late" if (now_ist.hour * 60 + now_ist.minute) > (OFFICE_START_HOUR * 60 + CHECK_IN_GRACE_MINUTES) else "present"

    record = {
        "user_email": user["email"],
        "user_name": user["full_name"],
        "date": _today_ist().isoformat(),
        "check_in_at": now_ist.astimezone(timezone.utc).isoformat(),
        "check_in_lat": payload.lat,
        "check_in_lng": payload.lng,
        "check_in_distance_m": distance,
        "status": status,
    }

    try:
        if existing:
            resp = supabase_data.client.table("attendance").update(record).eq("id", existing["id"]).execute()
        else:
            resp = supabase_data.client.table("attendance").insert(record).execute()
        logger.info("Check-in: {} at {}m from office, status={}", user["email"], distance, status)
        return resp.data[0] if resp.data else record
    except Exception as e:
        logger.error("Check-in failed for {}: {}", user["email"], e)
        raise HTTPException(status_code=500, detail="Failed to record check-in")


@router.post("/check-out")
async def check_out(payload: LocationPayload, request: Request):
    user = _current_user(request)
    distance = round(_haversine_m(payload.lat, payload.lng, OFFICE_LAT, OFFICE_LNG), 1)

    if distance > OFFICE_RADIUS_M:
        raise HTTPException(
            status_code=403,
            detail=f"You're {distance:.0f}m from the office — you must be within {OFFICE_RADIUS_M}m to check out."
        )

    existing = _get_today_record(user["email"])
    if not existing or not existing.get("check_in_at"):
        raise HTTPException(status_code=400, detail="You haven't checked in today.")
    if existing.get("check_out_at"):
        raise HTTPException(status_code=400, detail="You've already checked out today.")

    now_ist = datetime.now(IST)
    left_early = (now_ist.hour, now_ist.minute) < (OFFICE_END_HOUR, 0)

    prior_status = existing.get("status") or "present"
    if left_early:
        status = "late_and_left_early" if prior_status == "late" else "left_early"
    else:
        status = prior_status

    update = {
        "check_out_at": now_ist.astimezone(timezone.utc).isoformat(),
        "check_out_lat": payload.lat,
        "check_out_lng": payload.lng,
        "check_out_distance_m": distance,
        "status": status,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }

    try:
        resp = supabase_data.client.table("attendance").update(update).eq("id", existing["id"]).execute()
        logger.info("Check-out: {} at {}m from office, status={}", user["email"], distance, status)
        return resp.data[0] if resp.data else {**existing, **update}
    except Exception as e:
        logger.error("Check-out failed for {}: {}", user["email"], e)
        raise HTTPException(status_code=500, detail="Failed to record check-out")


@router.get("/today")
async def today_status(request: Request):
    user = _current_user(request)
    record = _get_today_record(user["email"])
    return {
        "office_lat": OFFICE_LAT,
        "office_lng": OFFICE_LNG,
        "office_radius_m": OFFICE_RADIUS_M,
        "office_hours": f"{OFFICE_START_HOUR}:00 AM - {OFFICE_END_HOUR - 12}:00 PM IST",
        "record": record,
    }


@router.get("/history")
async def get_history(request: Request, days: int = 30):
    user = _current_user(request)
    _deny_if_own_blocked(user, vis.HIDE_ATTENDANCE)
    cutoff = (_today_ist() - timedelta(days=days)).isoformat()
    try:
        resp = (
            supabase_data.client.table("attendance")
            .select("*")
            .eq("user_email", user["email"])
            .gte("date", cutoff)
            .order("date", desc=True)
            .execute()
        )
        return resp.data or []
    except Exception as e:
        logger.error("Failed to fetch attendance history for {}: {}", user["email"], e)
        raise HTTPException(status_code=500, detail="Failed to fetch attendance history")


@router.get("/team")
async def get_team_attendance(request: Request, date: Optional[str] = None):
    """Admin/Manager view: everyone's attendance for a given day (default today),
    including counselors who haven't checked in at all."""
    user = _current_user(request)
    if not _view_all(user, vis.HIDE_ATTENDANCE):
        raise HTTPException(status_code=403, detail="Admin or Manager role required")

    target_date = date or _today_ist().isoformat()

    try:
        users_resp = supabase_data.client.table("users").select("full_name,email,role,is_active").eq("is_active", True).execute()
        all_users = users_resp.data or []

        att_resp = supabase_data.client.table("attendance").select("*").eq("date", target_date).execute()
        by_email = {a["user_email"]: a for a in (att_resp.data or [])}

        rows = []
        for u in all_users:
            record = by_email.get(u["email"])
            rows.append({
                "user_name": u["full_name"],
                "user_email": u["email"],
                "role": u["role"],
                "check_in_at": record.get("check_in_at") if record else None,
                "check_out_at": record.get("check_out_at") if record else None,
                "status": record.get("status") if record else "absent",
            })
        rows.sort(key=lambda r: (r["status"] == "absent", r["user_name"] or ""))
        return {"date": target_date, "rows": rows}
    except Exception as e:
        logger.error("Failed to fetch team attendance: {}", e)
        raise HTTPException(status_code=500, detail="Failed to fetch team attendance")


@router.get("/report")
async def monthly_report(
    request: Request,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    month: Optional[str] = None,
    user_email: Optional[str] = None,
):
    """Attendance records for a date range or month, for a specific user or all users."""
    current = _current_user(request)
    _deny_if_own_blocked(current, vis.HIDE_ATTENDANCE)
    is_admin = _view_all(current, vis.HIDE_ATTENDANCE)

    if not is_admin:
        user_email = current["email"]

    # Resolve date range
    if date_from and date_to:
        pass  # use as-is
    elif month:
        try:
            year, mon = map(int, month.split("-"))
        except ValueError:
            raise HTTPException(status_code=400, detail="month must be YYYY-MM")
        _, dim = _monthrange(year, mon)
        date_from = f"{year}-{mon:02d}-01"
        date_to   = f"{year}-{mon:02d}-{dim:02d}"
    else:
        raise HTTPException(status_code=400, detail="Provide date_from+date_to or month")

    try:
        q = (
            supabase_data.client.table("attendance")
            .select("*")
            .gte("date", date_from)
            .lte("date", date_to)
        )
        if user_email:
            q = q.eq("user_email", user_email)
        resp = q.order("date").order("user_name").execute()
        return {"date_from": date_from, "date_to": date_to, "records": resp.data or []}
    except Exception as exc:
        logger.error("monthly_report failed: {}", exc)
        raise HTTPException(status_code=500, detail="Failed to fetch attendance report")


class AdminMarkPayload(BaseModel):
    user_email: str
    user_name: str
    date: str           # YYYY-MM-DD
    status: str         # present | late | left_early | late_and_left_early | half_day | absent
    check_in_at: Optional[str] = None   # full ISO string (UTC) or null
    check_out_at: Optional[str] = None  # full ISO string (UTC) or null


@router.put("/admin-mark")
async def admin_mark_attendance(payload: AdminMarkPayload, request: Request):
    """Admin override: upsert an attendance record for any user on any date."""
    current = _current_user(request)
    if not _view_all(current, vis.HIDE_ATTENDANCE):
        raise HTTPException(status_code=403, detail="Admin role required")

    VALID_STATUSES = {"present", "late", "left_early", "late_and_left_early", "half_day", "absent"}
    if payload.status not in VALID_STATUSES:
        raise HTTPException(status_code=400, detail=f"status must be one of {VALID_STATUSES}")

    _deny_if_payroll_locked(payload.date)

    try:
        now = datetime.now(timezone.utc).isoformat()
        record = {
            "user_email": payload.user_email,
            "user_name":  payload.user_name,
            "date":       payload.date,
            "status":     payload.status,
            "marked_by":  current["email"],
            "marked_at":  now,
            "updated_at": now,
        }
        # the person's real check-in times stay on record unless new ones are given
        record.update({k: v for k, v in (("check_in_at", payload.check_in_at), ("check_out_at", payload.check_out_at)) if v})
        existing = (supabase_data.client.table("attendance")
                    .select("id")
                    .eq("user_email", payload.user_email)
                    .eq("date", payload.date)
                    .execute())

        def write(row):
            table = supabase_data.client.table("attendance")
            return (table.update(row).eq("id", existing.data[0]["id"]) if existing.data else table.insert(row)).execute()
        try:
            resp = write(record)
        except Exception as first:
            if "marked_" not in str(first):
                raise
            logger.warning("attendance is missing the marked_by columns; saving without them: {}", first)
            resp = write({k: v for k, v in record.items() if not k.startswith("marked_")})
        logger.info("Admin mark: {} → {} {} on {}", current["email"], payload.user_email, payload.status, payload.date)
        return resp.data[0] if resp.data else record
    except Exception as e:
        logger.error("Admin mark failed: {}", e)
        raise HTTPException(status_code=500, detail="Failed to mark attendance")


# ── Festivals / Holidays ─────────────────────────────────────────────────────
# A date listed here is a paid day for EVERY employee — the attendance report
# and salary calculator treat it like a week-off (counts as payable, never absent).

class FestivalPayload(BaseModel):
    date: str   # YYYY-MM-DD
    name: str


@router.get("/festivals")
async def list_festivals(
    request: Request,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    month: Optional[str] = None,
):
    """List festival/holiday dates. Any authenticated user can read them —
    they're needed to render reports and compute salary for everyone."""
    _current_user(request)

    if month and not (date_from and date_to):
        try:
            year, mon = map(int, month.split("-"))
        except ValueError:
            raise HTTPException(status_code=400, detail="month must be YYYY-MM")
        _, dim = _monthrange(year, mon)
        date_from = f"{year}-{mon:02d}-01"
        date_to   = f"{year}-{mon:02d}-{dim:02d}"

    try:
        q = supabase_data.client.table("attendance_festivals").select("*")
        if date_from:
            q = q.gte("date", date_from)
        if date_to:
            q = q.lte("date", date_to)
        resp = q.order("date").execute()
        return resp.data or []
    except Exception as e:
        logger.error("Failed to list festivals: {}", e)
        raise HTTPException(status_code=500, detail="Failed to list festivals")


@router.post("/festivals")
async def add_festival(payload: FestivalPayload, request: Request):
    """Add (or rename) a festival/holiday date. Admin only."""
    current = _current_user(request)
    if not _view_all(current, vis.HIDE_ATTENDANCE):
        raise HTTPException(status_code=403, detail="Admin role required")

    name = (payload.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Festival name is required")
    try:
        datetime.strptime(payload.date, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD")
    _deny_if_payroll_locked(payload.date)

    record = {
        "date": payload.date,
        "name": name,
        "created_by": current["email"],
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        existing = (supabase_data.client.table("attendance_festivals")
                    .select("id").eq("date", payload.date).execute())
        if existing.data:
            resp = (supabase_data.client.table("attendance_festivals")
                    .update({"name": name, "updated_at": record["updated_at"]})
                    .eq("id", existing.data[0]["id"]).execute())
        else:
            resp = supabase_data.client.table("attendance_festivals").insert(record).execute()
        logger.info("Festival {} on {} by {}", name, payload.date, current["email"])
        return resp.data[0] if resp.data else record
    except Exception as e:
        logger.error("Failed to add festival: {}", e)
        raise HTTPException(status_code=500, detail="Failed to add festival")


@router.delete("/festivals/{festival_id}")
async def delete_festival(festival_id: int, request: Request):
    """Remove a festival/holiday date. Admin only."""
    current = _current_user(request)
    if not _view_all(current, vis.HIDE_ATTENDANCE):
        raise HTTPException(status_code=403, detail="Admin role required")
    try:
        found = supabase_data.client.table("attendance_festivals").select("date").eq("id", festival_id).execute().data or []
        if found:
            _deny_if_payroll_locked(found[0]["date"])
        supabase_data.client.table("attendance_festivals").delete().eq("id", festival_id).execute()
        logger.info("Festival {} removed by {}", festival_id, current["email"])
        return {"ok": True}
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to delete festival: {}", e)
        raise HTTPException(status_code=500, detail="Failed to delete festival")


def _festival_map(date_from: str, date_to: str) -> dict:
    """{ 'YYYY-MM-DD': name } for the given range."""
    try:
        resp = (supabase_data.client.table("attendance_festivals")
                .select("date,name").gte("date", date_from).lte("date", date_to).execute())
        return {r["date"]: r["name"] for r in (resp.data or [])}
    except Exception as e:
        logger.error("Failed to load festival map: {}", e)
        return {}


@router.get("/export-csv")
async def export_attendance_csv(
    request: Request,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    month: Optional[str] = None,
    user_email: Optional[str] = None,
):
    """Download attendance report as CSV for a date range or month."""
    current = _current_user(request)
    _deny_if_own_blocked(current, vis.HIDE_ATTENDANCE)
    is_admin = _view_all(current, vis.HIDE_ATTENDANCE)

    if not is_admin:
        user_email = current["email"]

    if date_from and date_to:
        pass
    elif month:
        try:
            year, mon = map(int, month.split("-"))
        except ValueError:
            raise HTTPException(status_code=400, detail="month must be YYYY-MM")
        _, dim = _monthrange(year, mon)
        date_from = f"{year}-{mon:02d}-01"
        date_to   = f"{year}-{mon:02d}-{dim:02d}"
    else:
        raise HTTPException(status_code=400, detail="Provide date_from+date_to or month")

    q = (
        supabase_data.client.table("attendance")
        .select("*")
        .gte("date", date_from)
        .lte("date", date_to)
    )
    if user_email:
        q = q.eq("user_email", user_email)
    resp = q.order("user_name").order("date").execute()
    records = resp.data or []

    # Index by (user, date)
    by_user_date = {}
    for r in records:
        by_user_date[(r["user_email"], r["date"])] = r

    # Collect distinct users
    users_seen = {}
    for r in records:
        users_seen[r["user_email"]] = r.get("user_name", r["user_email"])
    if not users_seen and user_email:
        users_seen[user_email] = user_email

    IST_OFF = timezone(timedelta(hours=5, minutes=30))

    def fmt_time(iso):
        if not iso:
            return ""
        try:
            return datetime.fromisoformat(iso).astimezone(IST_OFF).strftime("%I:%M %p")
        except Exception:
            return iso

    STATUS_LABEL = {
        "present": "Present",
        "late": "Late",
        "left_early": "Left Early",
        "late_and_left_early": "Late & Left Early",
        "half_day": "Half Day",
        "absent": "Absent",
    }

    output = _io.StringIO()
    writer = _csv.writer(output)
    writer.writerow(["Employee", "Date", "Day", "Status", "Check In", "Check Out"])

    from datetime import date as _date
    today = _today_ist()
    festivals = _festival_map(date_from, date_to)
    _start = _date.fromisoformat(date_from)
    _end   = _date.fromisoformat(date_to)
    _days  = [_start + timedelta(days=i) for i in range((_end - _start).days + 1)]
    for email, name in sorted(users_seen.items(), key=lambda x: x[1]):
        for dt in _days:
            date_str = dt.isoformat()
            day_name = dt.strftime("%a")
            if date_str in festivals:  # paid festival / holiday for everyone
                writer.writerow([name, date_str, day_name, f"Festival — {festivals[date_str]}", "", ""])
                continue
            if dt.weekday() == 6:  # Sunday
                writer.writerow([name, date_str, day_name, "Week Off", "", ""])
                continue
            if dt > today:
                continue
            rec = by_user_date.get((email, date_str))
            status = "Absent"
            if rec:
                status = "Half Day" if payroll_run.is_half_day(rec) else STATUS_LABEL.get(rec["status"], rec["status"])
            writer.writerow([
                name, date_str, day_name, status,
                fmt_time(rec.get("check_in_at") if rec else None),
                fmt_time(rec.get("check_out_at") if rec else None),
            ])

    output.seek(0)
    label = f"{date_from}_to_{date_to}"
    filename = f"attendance_{label}{'_' + user_email.split('@')[0] if user_email else ''}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── Salary Slips ─────────────────────────────────────────────────────────────

@router.get("/salary-slips")
async def list_salary_slips(
    request: Request,
    month: Optional[str] = None,
    user_email: Optional[str] = None,
):
    current = _current_user(request)
    _deny_if_own_blocked(current, vis.HIDE_PAYROLL)
    is_admin = _view_all(current, vis.HIDE_PAYROLL)
    if not is_admin:
        user_email = current["email"]
    try:
        q = supabase_data.client.table("salary_slips").select("*")
        if month:
            q = q.eq("month", month)
        if user_email:
            q = q.eq("user_email", user_email)
        resp = q.order("created_at", desc=True).execute()
        return resp.data or []
    except Exception as e:
        logger.error("Failed to list salary slips: {}", e)
        raise HTTPException(status_code=500, detail="Failed to list salary slips")


@router.delete("/salary-slips/{slip_id}")
async def delete_salary_slip(slip_id: int, request: Request):
    """Delete a saved salary slip. Admin only."""
    current = _current_user(request)
    if not _view_all(current, vis.HIDE_PAYROLL):
        raise HTTPException(status_code=403, detail="Admin role required to delete salary slips")
    try:
        existing = (supabase_data.client.table("salary_slips")
                    .select("*").eq("id", slip_id).execute())
        if not existing.data:
            raise HTTPException(status_code=404, detail="Salary slip not found")
        if existing.data[0].get("from_run"):
            raise HTTPException(status_code=409, detail="This slip belongs to a monthly payroll. Reopen that month on the Payroll page instead.")
        supabase_data.client.table("salary_slips").delete().eq("id", slip_id).execute()
        logger.info("Salary slip {} ({} {}) deleted by {}", slip_id,
                    existing.data[0].get("user_email"), existing.data[0].get("month"), current["email"])
        return {"ok": True}
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to delete salary slip {}: {}", slip_id, e)
        raise HTTPException(status_code=500, detail="Failed to delete salary slip")


# ── Salary Advances ───────────────────────────────────────────────────────────

MONTH_RE = r"^\d{4}-(0[1-9]|1[0-2])$"


def _recoveries() -> list:
    try:
        return supabase_data.client.table("advance_recoveries").select("*").order("id").execute().data or []
    except Exception as e:  # table missing until the migration is applied
        logger.warning("advance_recoveries unavailable: {}", e)
        return []


class AdvancePayload(BaseModel):
    user_email: str
    user_name: str
    amount: float = Field(gt=0, le=10_000_000)
    given_date: Optional[str] = None
    deduct_month: Optional[str] = Field(None, pattern=MONTH_RE)      # start taking it back from this salary
    monthly_amount: Optional[float] = Field(None, gt=0, le=10_000_000)   # empty = all at once
    notes: Optional[str] = None


@router.get("/advances")
async def list_advances(request: Request, user_email: Optional[str] = None,
                        status: Optional[str] = None):
    current = _current_user(request)
    _deny_if_own_blocked(current, vis.HIDE_PAYROLL)
    is_admin = _view_all(current, vis.HIDE_PAYROLL)
    if not is_admin:
        user_email = current["email"]
    try:
        q = supabase_data.client.table("salary_advances").select("*")
        if user_email:
            q = q.eq("user_email", user_email)
        if status:
            q = q.eq("status", status)
        rows = q.order("created_at", desc=True).execute().data or []
        taken = _recoveries() if rows else []
        return [{**a, "balance": payroll_run.advance_balance(a, taken)} for a in rows]
    except Exception as e:
        logger.error("Failed to list advances: {}", e)
        raise HTTPException(status_code=500, detail="Failed to list advances")


@router.post("/advances")
async def create_advance(payload: AdvancePayload, request: Request):
    current = _current_user(request)
    if not _view_all(current, vis.HIDE_PAYROLL):
        raise HTTPException(status_code=403, detail="Admin role required")
    try:
        record = {
            "user_email":   payload.user_email,
            "user_name":    payload.user_name,
            "amount":       payload.amount,
            "given_date":   payload.given_date or _today_ist().isoformat(),
            "deduct_month": payload.deduct_month,
            "notes":        payload.notes,
            "status":       "pending",
            "created_by":   current["email"],
            **({"monthly_amount": payload.monthly_amount} if payload.monthly_amount else {}),
        }
        resp = supabase_data.client.table("salary_advances").insert(record).execute()
        logger.info("Advance recorded: {} ₹{} for {}", current["email"], payload.amount, payload.user_email)
        return resp.data[0] if resp.data else record
    except Exception as e:
        logger.error("Failed to create advance: {}", e)
        raise HTTPException(status_code=500, detail="Failed to create advance")


class AdvancePlan(BaseModel):
    deduct_month: Optional[str] = Field(None, pattern=MONTH_RE)
    monthly_amount: Optional[float] = Field(None, gt=0, le=10_000_000)


@router.put("/advances/{advance_id}")
def plan_advance(advance_id: int, payload: AdvancePlan, request: Request):
    """Change how an open advance is taken back: from which salary, and how much a month."""
    current = _current_user(request)
    if not _view_all(current, vis.HIDE_PAYROLL):
        raise HTTPException(status_code=403, detail="Admin role required")
    try:
        rows = (supabase_data.client.table("salary_advances").update(payload.model_dump())
                .eq("id", advance_id).eq("status", "pending").execute().data)
    except Exception as e:
        logger.error("Failed to update advance: {}", e)
        raise HTTPException(status_code=500, detail="Failed to update advance")
    if not rows:
        raise HTTPException(status_code=404, detail="Open advance not found")
    logger.info("Advance {} plan changed by {}", advance_id, current["email"])
    return rows[0]


@router.delete("/advances/{advance_id}")
async def delete_advance(advance_id: int, request: Request):
    """Remove an advance recorded by mistake. Salary slips already saved keep their figures."""
    current = _current_user(request)
    if not _view_all(current, vis.HIDE_PAYROLL):
        raise HTTPException(status_code=403, detail="Admin role required")
    if any(r["advance_id"] == advance_id for r in _recoveries()):
        raise HTTPException(status_code=409, detail="Part of this advance was already taken from a salary, so it can't be deleted")
    try:
        resp = supabase_data.client.table("salary_advances").delete().eq("id", advance_id).execute()
    except Exception as e:
        logger.error("Failed to delete advance: {}", e)
        raise HTTPException(status_code=500, detail="Failed to delete advance")
    if not resp.data:
        raise HTTPException(status_code=404, detail="Advance not found")
    logger.info("Advance {} deleted by {}", advance_id, current["email"])
    return {"ok": True}
