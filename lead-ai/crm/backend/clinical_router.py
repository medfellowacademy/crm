"""
Operations -> Clinical Training: every enrolled doctor with their payment position and clinical training
(hospital, dates, status).

Money comes from the same records and maths as the Payments page. Training records live in `hospital_students`
(the table behind the Hospitals page), linked to the doctor by `lead_id`, so both pages show the same thing.
Scoped like leads: Manager/Team Leader -> their reporting subtree, Super Admin -> everyone.
"""

from collections import Counter
from datetime import date, datetime, timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

import payments_analytics as pa
import payments_router as payments
import rbac
from auth import get_current_user
from logger_config import logger
from rbac import require_team_leader_up
from schemas import HospitalStudentSession
from sanitize import sanitize_text
from supabase_data_layer import supabase_data

router = APIRouter(prefix="/api/clinical-training", tags=["clinical-training"],
                   dependencies=[Depends(require_team_leader_up)])

# stored statuses that are decided by a person; otherwise the dates decide
_MANUAL = ("Completed", "On Hold", "Dropped")

# what a doctor needs before travelling
CHECKLIST = ("passport", "visa", "licence", "flight", "stay")
WARN_DAYS = 30


class TrainingBody(BaseModel):
    id: Optional[int] = None                 # set = change that record, else add one
    hospital_id: Optional[int] = None        # may be decided later
    department: Optional[str] = None
    supervisor: Optional[str] = None
    start_date: date
    end_date: Optional[date] = None
    status: Literal["Ongoing", "Completed", "On Hold", "Dropped"] = "Ongoing"   # Ongoing = follow the dates
    notes: Optional[str] = None
    checklist: Optional[dict] = None         # {item in CHECKLIST: done}; None = leave as it is
    branch_label: Optional[str] = None
    required_hours: Optional[float] = Field(default=None, ge=0, le=10000)
    sessions: Optional[list[HospitalStudentSession]] = Field(default=None, max_length=1000)   # the hours log

    @field_validator("department", "supervisor", "notes", "branch_label", mode="before")
    @classmethod
    def _clean(cls, v):
        return sanitize_text(v, max_length=1000) if v else None

    @field_validator("checklist")
    @classmethod
    def _known_items(cls, v):
        return None if v is None else {k: bool(v.get(k)) for k in CHECKLIST}


class BulkBody(BaseModel):
    lead_ids: list[str] = Field(min_length=1, max_length=300)
    hospital_id: Optional[int] = None
    department: Optional[str] = None
    supervisor: Optional[str] = None
    start_date: date
    end_date: Optional[date] = None
    notes: Optional[str] = None

    @field_validator("department", "supervisor", "notes", mode="before")
    @classmethod
    def _clean(cls, v):
        return sanitize_text(v, max_length=1000) if v else None


def training_status(record: Optional[dict], today: date) -> str:
    if not record:
        return "Not scheduled"
    if record.get("status") in _MANUAL:
        return record["status"]
    start, end = pa.parse_day(record.get("start_date")), pa.parse_day(record.get("end_date"))
    if not start:
        return "Not scheduled"
    if start > today:
        return "Upcoming"
    if end and end < today:
        return "Completed"
    return "Ongoing"


def current_record(records: list) -> Optional[dict]:
    """The record that describes a doctor now: the newest start date among those not dropped."""
    live = [r for r in records if r.get("status") != "Dropped"] or records
    return max(live, key=lambda r: (str(r.get("start_date") or ""), r.get("id") or 0), default=None)


def student_row(lead: dict, records: list, today: date, courses: int = 1) -> dict:
    money = pa.finance_for(lead, today)
    emis = pa.emis_of(lead)
    schedule = [{"label": pa.instalment_label(emis, i), "date": str(e.get("date") or "")[:10],
                 "amount": pa._num(e.get("amount")),
                 "status": "overdue" if pa.is_overdue(e, today) else (e.get("status") or "pending"),
                 "paid_date": str(e.get("paid_date") or "")[:10] or None}
                for i, e in enumerate(emis)]
    coming = sorted((s for s, e in zip(schedule, emis) if pa.is_open(e) and s["date"]), key=lambda s: s["date"])
    record = current_record(records)
    status = training_status(record, today)
    start = pa.parse_day((record or {}).get("start_date"))
    days = (start - today).days if start else None
    # fees still to collect from someone who is about to travel, or is already training
    travelling = status == "Ongoing" or (status == "Upcoming" and days is not None and days <= WARN_DAYS)
    warning = ("overdue" if money["overdue"] > 0 else "balance") if travelling and money["balance"] > 0 else None
    ticked = (record or {}).get("checklist") or {}
    return {
        "lead_id": lead.get("lead_id"), "name": lead.get("full_name"), "phone": lead.get("phone"),
        "email": lead.get("email"), "country": lead.get("country"), "course": lead.get("course_interested"),
        "counselor": lead.get("assigned_to"), "company": lead.get("company"),
        "enroll_date": str(lead.get("enroll_date") or lead.get("enrolled_at") or "")[:10] or None,
        "total": money["total"], "collected": money["collected"], "balance": money["balance"],
        "overdue": money["overdue"], "payment_status": money["status"], "schedule": schedule,
        "next_due": coming[0] if coming else None, "course_count": courses,
        "training": record, "training_status": status, "days_to_start": days, "fee_warning": warning,
        "checklist_done": sum(1 for k in CHECKLIST if ticked.get(k)) if record else None,
        "training_count": len(records),
        "history": sorted(records, key=lambda r: str(r.get("start_date") or ""), reverse=True),
    }


def _records(lead_ids: list) -> dict:
    out: dict = {}
    for i in range(0, len(lead_ids), 100):
        rows = (supabase_data.client.table("hospital_students").select("*")
                .in_("lead_id", lead_ids[i:i + 100]).order("id").execute().data or [])
        for r in rows:
            out.setdefault(r["lead_id"], []).append(r)
    return out


def arrival_notifications(scope_names: Optional[list], today: date) -> list:
    """One reminder per doctor starting within 30 days, and a second one inside the last 7 days (their ids differ,
    so reading the first does not hide the second)."""
    rows = (supabase_data.client.table("hospital_students").select("lead_id,start_date,status")
            .gte("start_date", today.isoformat()).lte("start_date", (today + timedelta(days=WARN_DAYS)).isoformat())
            .execute().data or [])
    starting = {}
    for r in rows:
        if r.get("lead_id") and r.get("status") not in _MANUAL:
            starting[r["lead_id"]] = min(r["start_date"], starting.get(r["lead_id"], r["start_date"]))
    if not starting:
        return []
    out = []
    for lead in payments.scoped_enrolled(scope_names):
        first = pa.parse_day(starting.get(lead.get("lead_id")))
        if not first:
            continue
        days = (first - today).days
        balance = pa.finance_for(lead, today)["balance"]
        when = "today" if days == 0 else f"in {days} day{'s' if days != 1 else ''}"
        out.append({
            "type": "arrival_7" if days <= 7 else "arrival_30",
            "severity": "warning" if days <= 7 or balance > 0 else "info",
            "title": f"Training starts {when} — {lead.get('full_name')}",
            "message": (f"{first.strftime('%d/%m/%Y')} · {lead.get('course_interested') or 'No course'}"
                        + (f" · fees pending ₹{balance:,.0f}" if balance > 0 else " · fees paid")),
            "lead_id": lead.get("id"), "lead_string_id": lead.get("lead_id"), "lead_name": lead.get("full_name"),
            "event_time": datetime.utcnow().isoformat(),
        })
    return out


@router.get("")
def list_students(current_user: dict = Depends(get_current_user)):
    try:
        today = pa.today_ist()
        leads = payments.scoped_enrolled(rbac.lead_scope_names(current_user))
        courses = Counter(l.get("primary_lead_id") or l.get("id") for l in leads)
        records = _records(sorted({l["lead_id"] for l in leads if l.get("lead_id")}))
        hospitals = (supabase_data.client.table("hospitals").select("id,name,city,country,locations,contact_person,contact_phone,contact_email")
                     .order("name").execute().data or [])
        return {
            "today": today.isoformat(),
            "hospitals": hospitals,
            "students": [student_row(l, records.get(l.get("lead_id"), []), today,
                                     courses[l.get("primary_lead_id") or l.get("id")]) for l in leads],
        }
    except Exception as e:
        logger.error(f"clinical training list error: {e}")
        raise HTTPException(status_code=500, detail="Failed to load clinical training")


@router.put("/{lead_id}")
def save_training(lead_id: str, body: TrainingBody, current_user: dict = Depends(get_current_user)):
    lead = payments._get_lead(lead_id, current_user)          # 404 outside the caller's scope
    if lead.get("status") != "Enrolled":
        raise HTTPException(status_code=400, detail="Training can be set only for enrolled doctors")
    if body.end_date and body.end_date < body.start_date:
        raise HTTPException(status_code=400, detail="The end date is before the start date")
    data = body.model_dump(exclude={"id"}, mode="json")
    # not sent = leave what is stored
    for key in ("checklist", "required_hours", "sessions"):
        if data.get(key) is None:
            data.pop(key, None)
    if "branch_label" not in body.model_fields_set:
        data.pop("branch_label", None)
    if "sessions" in data:
        data["completed_hours"] = round(sum(s["hours"] for s in data["sessions"]), 2)
    data["updated_at"] = datetime.utcnow().isoformat()
    table = supabase_data.client.table("hospital_students")
    if body.id:
        found = table.select("id").eq("id", body.id).eq("lead_id", lead_id).limit(1).execute().data
        if not found:
            raise HTTPException(status_code=404, detail="Training record not found")
        res = supabase_data.client.table("hospital_students").update(data).eq("id", body.id).execute()
    else:
        data.update({"lead_id": lead_id, "full_name": lead.get("full_name") or lead_id, "email": lead.get("email"),
                     "phone": lead.get("phone"), "created_by": current_user.get("full_name")})
        res = table.insert(data).execute()
    return res.data[0] if res.data else {}


@router.post("/bulk")
def save_many(body: BulkBody, current_user: dict = Depends(get_current_user)):
    """The same hospital and dates for several doctors. An open training is updated (only the fields given here);
    a doctor with none, or only finished ones, gets a new record."""
    if body.end_date and body.end_date < body.start_date:
        raise HTTPException(status_code=400, detail="The end date is before the start date")
    today = pa.today_ist()
    mine = {l["lead_id"]: l for l in payments.scoped_enrolled(rbac.lead_scope_names(current_user)) if l.get("lead_id")}
    wanted = [i for i in dict.fromkeys(body.lead_ids) if i in mine]
    records = _records(wanted)
    data = {k: v for k, v in body.model_dump(exclude={"lead_ids"}, mode="json").items() if v is not None}
    data["updated_at"] = datetime.utcnow().isoformat()
    new = []
    for lead_id in wanted:
        record = current_record(records.get(lead_id, []))
        if record and record.get("status") != "Dropped" and training_status(record, today) != "Completed":
            patch = dict(data)
            old_end = pa.parse_day(record.get("end_date"))
            if not body.end_date and old_end and old_end < body.start_date:
                patch["end_date"] = None
            supabase_data.client.table("hospital_students").update(patch).eq("id", record["id"]).execute()
        else:
            lead = mine[lead_id]
            new.append({**data, "lead_id": lead_id, "full_name": lead.get("full_name") or lead_id, "email": lead.get("email"),
                        "phone": lead.get("phone"), "status": "Ongoing", "created_by": current_user.get("full_name")})
    if new:
        # one request, and every row carries the same columns
        keys = {k for r in new for k in r}
        supabase_data.client.table("hospital_students").insert([{k: r.get(k) for k in keys} for r in new]).execute()
    return {"saved": len(wanted), "skipped": len(set(body.lead_ids)) - len(wanted)}


@router.delete("/{lead_id}/{record_id}")
def remove_training(lead_id: str, record_id: int, current_user: dict = Depends(get_current_user)):
    payments._get_lead(lead_id, current_user)
    supabase_data.client.table("hospital_students").delete().eq("id", record_id).eq("lead_id", lead_id).execute()
    return {"ok": True}
