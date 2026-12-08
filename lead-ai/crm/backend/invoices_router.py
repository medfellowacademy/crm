"""
Payment receipts / invoices - `/api/invoices/*`. Super Admin only (enforced here, not just hidden in the page).

  GET  /settings            invoice number prefix (MFA-VS) and the number today's next invoice would get
  PUT  /settings            change the prefix

Numbers: <prefix>-<year>-<MMDD of the invoice date>/<n>, where n counts the invoices of that date (1, 2, 3 ...)
and starts again at 1 on every new date. Cancelled invoices keep their number, so a number is never reused.
  GET  /pending             payments received from enrolled doctors that have no invoice yet
  GET  /register            invoices issued (newest first), optionally for one month
  GET  /lead/{lead_id}      one doctor's received payments, each with its invoice (if any) and the default values
  POST /preview             the PDF exactly as it would be sent (number shown as "Preview"), nothing saved
  POST /send                issue the invoice (fixed number, PDF stored) and email it to the doctor;
                            for a payment that already has one, send that same invoice again
  GET  /{id}/pdf            download an issued invoice
  POST /{id}/cancel         cancel an invoice issued by mistake (its number is kept, never reused)
"""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

import email_router
import invoices as iv
from logger_config import logger
from rbac import require_roles
from supabase_data_layer import supabase_data

router = APIRouter(prefix="/api/invoices", tags=["invoices"])
ADMIN = require_roles("Super Admin")
BUCKET = "crm-documents"
IST = timezone(timedelta(hours=5, minutes=30))
NOT_READY = "Invoices are not switched on yet: run the migration 20261208_invoices.sql in Supabase."


def _db():
    return supabase_data.client


def _today() -> date:
    return datetime.now(IST).date()


class InvoiceInput(BaseModel):
    lead_id: str = Field(min_length=1, max_length=100)
    payment_key: str = Field(pattern=r"^(reg|emi)-\d{1,3}$")
    currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")
    amount: Optional[float] = Field(default=None, gt=0, le=100_000_000)
    payment_mode: str = Field(default="Link Transfer", min_length=1, max_length=40)
    description: Optional[str] = Field(default=None, max_length=80)
    received_from: Optional[str] = Field(default=None, max_length=120)
    invoice_date: Optional[date] = None


class SendBody(InvoiceInput):
    subject: Optional[str] = Field(default=None, max_length=200)
    message: Optional[str] = Field(default=None, max_length=5000)


class SettingsBody(BaseModel):
    prefix: str = Field(min_length=1, max_length=20)


class CancelBody(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


# -- helpers ----------------------------------------------------------------

def _settings() -> dict:
    try:
        rows = _db().table("invoice_settings").select("*").eq("id", 1).limit(1).execute().data or []
    except Exception as e:  # noqa: BLE001
        logger.warning("invoice_settings unavailable: {}", e)
        raise HTTPException(status_code=503, detail=NOT_READY)
    return rows[0] if rows else {"prefix": "MFA-VS", "next_seq": 12}


def _next_seq(invoice_date: date) -> int:
    """How many invoices already carry this invoice date (cancelled ones included), plus one."""
    rows = (_db().table("invoices").select("seq").eq("invoice_date", invoice_date.isoformat())
            .order("seq", desc=True).limit(1).execute().data or [])
    return int(rows[0]["seq"]) + 1 if rows else 1


def _lead(lead_id: str) -> dict:
    rows = _db().table("leads").select("*").eq("lead_id", lead_id).limit(1).execute().data or []
    if not rows:
        raise HTTPException(status_code=404, detail="Lead not found")
    return rows[0]


def _issued(lead_internal_id: int) -> dict:
    rows = (_db().table("invoices").select("*").eq("lead_id", lead_internal_id).eq("status", "issued").execute().data or [])
    return {r["payment_key"]: r for r in rows}


def _values(body: InvoiceInput, lead: dict, payment: dict) -> dict:
    """What goes on the invoice: the payment from the CRM, plus the currency / amount actually received."""
    currency = body.currency.upper()
    if currency not in iv.CURRENCIES:
        raise HTTPException(status_code=422, detail="Choose a currency from the list")
    amount = body.amount if body.amount is not None else (payment["amount_inr"] if currency == "INR" else None)
    if not amount:
        raise HTTPException(status_code=422, detail=f"Enter the amount received in {currency}")
    if not payment["date"]:
        raise HTTPException(status_code=422, detail="This payment has no date in the CRM. Add the date it was received first.")
    received_from = (body.received_from or "").strip() or iv.doctor_name(lead.get("full_name"))
    if not received_from:
        raise HTTPException(status_code=422, detail="Enter who the payment was received from")
    invoice_date = body.invoice_date or _today()
    if invoice_date > _today():
        raise HTTPException(status_code=422, detail="The invoice date cannot be in the future")
    if invoice_date < payment["date"]:
        raise HTTPException(status_code=422, detail="The invoice date cannot be before the payment date")
    return {"payment_date": payment["date"], "invoice_date": invoice_date, "received_from": received_from,
            "program": lead.get("course_interested") or "", "payment_mode": body.payment_mode.strip(),
            "description": (body.description or "").strip() or payment["description"], "amount": round(float(amount), 2),
            "currency": currency, "amount_inr": payment["amount_inr"]}


def _pdf_of(row: dict) -> bytes:
    """The stored PDF of an issued invoice (rebuilt from its saved values if the file is missing)."""
    if row.get("pdf_path"):
        try:
            return _db().storage.from_(BUCKET).download(row["pdf_path"])
        except Exception as e:  # noqa: BLE001
            logger.warning("invoice pdf {} unreadable, rebuilding: {}", row.get("invoice_no"), e)
    return iv.render_pdf({**row, "payment_date": date.fromisoformat(str(row["payment_date"])[:10]),
                          "invoice_date": date.fromisoformat(str(row["invoice_date"])[:10])})


def _email(row: dict, lead: dict, actor: dict, subject: Optional[str], message: Optional[str]) -> dict:
    """Send the invoice to the doctor from the Super Admin's connected mailbox, and record the result."""
    pdf = _pdf_of(row)
    amount = iv.money(row["amount"], row["currency"])
    subject = (subject or "").strip() or f"Payment Receipt / Invoice {row['invoice_no']} - MedFellow Academy"
    message = (message or "").strip() or (
        f"Dear {row['received_from']},\n\n"
        f"Thank you for your payment of {amount} towards the {row.get('program') or 'programme'} "
        f"({row['description']}), received on {iv.long_date(date.fromisoformat(str(row['payment_date'])[:10]))}.\n\n"
        f"Please find attached your payment receipt / invoice {row['invoice_no']}.\n\n"
        "If you have any questions, simply reply to this email or call us on +91 99850 44993.\n\n"
        "Warm regards,\nFinance & Admissions Team\nMedFellow Academy")
    try:
        result = email_router.send_to_lead(actor, lead, subject, message,
                                           extra_files=[(iv.file_name(row["invoice_no"], row["received_from"]), "application/pdf", pdf)])
    except HTTPException as e:
        _db().table("invoices").update({"send_error": str(e.detail)[:300]}).eq("id", row["id"]).execute()
        raise HTTPException(status_code=e.status_code,
                            detail=f"Invoice {row['invoice_no']} is saved, but the email was not sent: {e.detail}")
    _db().table("invoices").update({"sent_to": result["to"], "sent_at": datetime.now(timezone.utc).isoformat(),
                                    "sent_count": int(row.get("sent_count") or 0) + 1, "send_error": None}).eq("id", row["id"]).execute()
    return result


def _public(row: dict) -> dict:
    keep = ("id", "invoice_no", "lead_ref", "payment_key", "description", "program", "received_from", "payment_date",
            "invoice_date", "payment_mode", "currency", "amount", "amount_inr", "status", "cancel_reason", "sent_to",
            "sent_at", "sent_count", "send_error", "created_by", "created_at")
    return {k: row.get(k) for k in keep}


# -- settings -------------------------------------------------------------------

@router.get("/settings")
def get_settings(user: dict = Depends(ADMIN)):
    s = _settings()
    today_next = _next_seq(_today())
    return {"prefix": s["prefix"], "next_today": today_next,
            "example": iv.invoice_number(s["prefix"], _today(), today_next),
            "currencies": iv.CURRENCIES, "payment_modes": iv.PAYMENT_MODES}


@router.put("/settings")
def put_settings(body: SettingsBody, user: dict = Depends(ADMIN)):
    prefix = body.prefix.strip().upper()
    if not iv.PREFIX_RE.match(prefix):
        raise HTTPException(status_code=422, detail="Use letters, numbers and dashes only, for example MFA-VS")
    _settings()
    _db().table("invoice_settings").update({"prefix": prefix, "updated_at": datetime.now(timezone.utc).isoformat()}).eq("id", 1).execute()
    return get_settings(user)


# -- lists ------------------------------------------------------------------------

@router.get("/lead/{lead_id}")
def lead_payments(lead_id: str, user: dict = Depends(ADMIN)):
    lead = _lead(lead_id)
    _settings()
    issued = _issued(lead["id"])
    payments = [{**p, "date": p["date"].isoformat() if p["date"] else None,
                 "invoice": _public(issued[p["key"]]) if p["key"] in issued else None}
                for p in iv.received_payments(lead)]
    return {"lead_id": lead["lead_id"], "name": lead.get("full_name"), "email": lead.get("email"),
            "payments": payments,
            "defaults": {"currency": iv.default_currency(lead.get("country")), "received_from": iv.doctor_name(lead.get("full_name")),
                         "program": lead.get("course_interested"), "country": lead.get("country")}}


@router.get("/pending")
def pending(days: int = Query(120, ge=1, le=3650), user: dict = Depends(ADMIN)):
    """Payments received in the last `days` days that have no invoice yet, newest first."""
    _settings()
    since = _today() - timedelta(days=days)
    leads, offset = [], 0
    while True:
        batch = (_db().table("leads").select("id,lead_id,full_name,email,country,course_interested,assigned_to,"
                                             "registration_fees,registration_payments,emi_details,enrolled_at")
                 .eq("status", "Enrolled").order("id").range(offset, offset + 999).execute().data or [])
        leads += batch
        if len(batch) < 1000:
            break
        offset += 1000
    done = set()
    rows = _db().table("invoices").select("lead_id,payment_key").eq("status", "issued").limit(20000).execute().data or []
    for r in rows:
        done.add((r["lead_id"], r["payment_key"]))
    out = []
    for lead in leads:
        for p in iv.received_payments(lead):
            if p["date"] and p["date"] >= since and (lead["id"], p["key"]) not in done:
                out.append({"lead_id": lead["lead_id"], "name": lead.get("full_name"), "email": lead.get("email"),
                            "course": lead.get("course_interested"), "counselor": lead.get("assigned_to"),
                            "payment_key": p["key"], "description": p["description"], "amount_inr": p["amount_inr"],
                            "date": p["date"].isoformat(), "currency": iv.default_currency(lead.get("country"))})
    out.sort(key=lambda r: r["date"], reverse=True)
    return {"payments": out, "since": since.isoformat()}


@router.get("/register")
def register(month: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}$"), user: dict = Depends(ADMIN)):
    _settings()
    q = _db().table("invoices").select("*").order("created_at", desc=True).limit(1000)
    if month:
        y, m = map(int, month.split("-"))
        start = date(y, m, 1)
        end = date(y + (m == 12), m % 12 + 1, 1)
        q = q.gte("invoice_date", start.isoformat()).lt("invoice_date", end.isoformat())
    return {"invoices": [_public(r) for r in q.execute().data or []]}


# -- preview / issue / send ----------------------------------------------------------

@router.post("/preview")
def preview(body: InvoiceInput, user: dict = Depends(ADMIN)):
    lead = _lead(body.lead_id)
    try:
        payment = iv.find_payment(lead, body.payment_key)
    except iv.InvoiceError as e:
        raise HTTPException(status_code=400, detail=str(e))
    values = _values(body, lead, payment)
    s = _settings()
    existing = _issued(lead["id"]).get(body.payment_key)
    number = (existing["invoice_no"] if existing
              else f"{iv.invoice_number(s['prefix'], values['invoice_date'], _next_seq(values['invoice_date']))} (preview)")
    pdf = _pdf_of(existing) if existing else iv.render_pdf({**values, "invoice_no": number})
    return Response(content=pdf, media_type="application/pdf", headers={"Content-Disposition": "inline; filename=preview.pdf"})


@router.post("/send")
def send(body: SendBody, user: dict = Depends(ADMIN)):
    lead = _lead(body.lead_id)
    if not (lead.get("email") or "").strip():
        raise HTTPException(status_code=400, detail="This doctor has no email address in the CRM. Add it first.")
    try:
        payment = iv.find_payment(lead, body.payment_key)
    except iv.InvoiceError as e:
        raise HTTPException(status_code=400, detail=str(e))
    _settings()
    existing = _issued(lead["id"]).get(body.payment_key)
    if existing:                                                     # resend: same number, same PDF, never a new invoice
        result = _email(existing, lead, user, body.subject, body.message)
        return {"invoice": _public({**existing, "sent_to": result["to"]}), "resent": True}

    values = _values(body, lead, payment)
    prefix = _settings()["prefix"]
    saved = None
    for _attempt in range(6):          # two people issuing on the same date at once: the loser takes the next number
        seq = _next_seq(values["invoice_date"])
        invoice_no = iv.invoice_number(prefix, values["invoice_date"], seq)
        row = {**values, "invoice_no": invoice_no, "seq": seq, "lead_id": lead["id"], "lead_ref": lead["lead_id"],
               "payment_key": body.payment_key, "status": "issued",
               "payment_date": values["payment_date"].isoformat(), "invoice_date": values["invoice_date"].isoformat(),
               "created_by": user.get("full_name") or user.get("email")}
        try:
            saved = _db().table("invoices").insert(row).execute().data[0]
            break
        except Exception as e:  # noqa: BLE001
            text = str(e)
            if "uq_invoices_payment" in text:
                raise HTTPException(status_code=409, detail="An invoice for this payment was just issued by someone else. Refresh the page.")
            if "invoice_no" in text or "invoices_invoice_no_key" in text:
                continue
            raise
    if saved is None:
        raise HTTPException(status_code=503, detail="Could not get a free invoice number just now. Please try again.")

    pdf = iv.render_pdf({**values, "invoice_no": saved["invoice_no"]})
    path = f"invoices/{values['invoice_date'].year}/{re.sub(r'[^A-Za-z0-9-]+', '_', saved['invoice_no'])}.pdf"
    try:
        _db().storage.from_(BUCKET).upload(path, pdf, {"content-type": "application/pdf"})
        _db().table("invoices").update({"pdf_path": path}).eq("id", saved["id"]).execute()
        saved["pdf_path"] = path
    except Exception as e:  # noqa: BLE001 - the invoice stands; its PDF is rebuilt from the saved values when needed
        logger.warning("invoice pdf upload failed for {}: {}", saved["invoice_no"], e)
    _email(saved, lead, user, body.subject, body.message)
    fresh = _db().table("invoices").select("*").eq("id", saved["id"]).limit(1).execute().data or [saved]
    return {"invoice": _public(fresh[0]), "resent": False}


@router.get("/{invoice_id}/pdf")
def download(invoice_id: int, user: dict = Depends(ADMIN)):
    rows = _db().table("invoices").select("*").eq("id", invoice_id).limit(1).execute().data or []
    if not rows:
        raise HTTPException(status_code=404, detail="Invoice not found")
    name = iv.file_name(rows[0]["invoice_no"], rows[0]["received_from"])
    return Response(content=_pdf_of(rows[0]), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/{invoice_id}/cancel")
def cancel(invoice_id: int, body: CancelBody, user: dict = Depends(ADMIN)):
    done = (_db().table("invoices").update({"status": "cancelled", "cancel_reason": body.reason.strip()})
            .eq("id", invoice_id).eq("status", "issued").execute().data)
    if not done:
        raise HTTPException(status_code=404, detail="Invoice not found, or already cancelled")
    return {"cancelled": True, "invoice_no": done[0]["invoice_no"]}

