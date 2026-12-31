"""MedFellow Academy payment receipts / invoices.

The page is the academy's own invoice design (assets/invoice_template.pdf: logo, header, seal, footer) with
the doctor-specific part printed on top, laid out like the invoices the finance team sends by hand:

    PAYMENT RECEIPT / INVOICE
    Invoice No / Payment Date / Invoice Date / Received From / Programs / Payment Mode / Payment Status
    Description | Qty | Amount | Status
    Total Amount Received
    Authorized by MedFellow Academy, Finance & Admissions Team

Pure helpers (numbering, wording, amounts, which payments exist) are kept apart from the PDF drawing so they
can be tested on their own.
"""

import io
import os
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import List, Optional

TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "invoice_template.pdf")

CURRENCIES = ["INR", "USD", "ZAR", "SAR", "AED", "QAR", "OMR", "KWD", "BHD", "GBP", "EUR", "CAD", "AUD", "SGD", "MYR", "NPR", "BDT", "LKR"]
COUNTRY_CURRENCY = {
    "india": "INR", "south africa": "ZAR", "rsa": "ZAR", "saudi arabia": "SAR", "ksa": "SAR", "united arab emirates": "AED", "uae": "AED", "qatar": "QAR",
    "oman": "OMR", "kuwait": "KWD", "bahrain": "BHD", "united kingdom": "GBP", "uk": "GBP", "canada": "CAD",
    "australia": "AUD", "singapore": "SGD", "malaysia": "MYR", "nepal": "NPR", "bangladesh": "BDT", "sri lanka": "LKR",
    "germany": "EUR", "france": "EUR", "ireland": "EUR", "italy": "EUR", "spain": "EUR", "netherlands": "EUR",
}
PAYMENT_MODES = ["Link Transfer", "Bank Transfer", "UPI", "Card", "Cash", "Cheque", "Other"]
PREFIX_RE = re.compile(r"^[A-Za-z0-9]+(-[A-Za-z0-9]+)*$")


class InvoiceError(Exception):
    """A message the user can act on."""


# -- wording ----------------------------------------------------------------

def ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        return f"{n}th"
    return f"{n}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th') }"


def long_date(d: date) -> str:
    """'1st Dec 2026', as on the academy's invoices."""
    return f"{ordinal(d.day)} {d.strftime('%b')} {d.year}"


def doctor_name(name: str) -> str:
    """'Dr. Firstname Lastname' whatever way the name was typed into the CRM."""
    clean = re.sub(r"^\s*(dr\.?\s+|dr\.)", "", str(name or "").strip(), flags=re.I).strip()
    return f"Dr. {clean}" if clean else ""


def default_currency(country: Optional[str]) -> str:
    return COUNTRY_CURRENCY.get(str(country or "").strip().lower(), "INR")


def money(amount, currency: str) -> str:
    """'1,630 SAR', '40,702 INR' (Indian grouping for rupees), '99.50 USD'."""
    q = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    whole = int(q)
    cents = int((q - whole) * 100)
    if currency == "INR":
        s = str(whole)
        head, tail = s[:-3], s[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        text = ",".join(([head] if head else []) + groups + [tail]) if head or groups else tail
    else:
        text = f"{whole:,}"
    return f"{text}.{cents:02d} {currency}" if cents else f"{text} {currency}"


def invoice_number(prefix: str, invoice_date: date, seq: int) -> str:
    """MFA-VS-2026-1203/11: prefix, year, month+day of the invoice date, then the how-many-th invoice of that date."""
    return f"{prefix}-{invoice_date.year}-{invoice_date.strftime('%m%d')}/{seq}"


# -- which payments a doctor has made ---------------------------------------

def _parse(value, fallback):
    if value is None:
        return fallback
    if isinstance(value, (list, dict)):
        return value
    try:
        import json
        out = json.loads(value)
        return out if isinstance(out, type(fallback)) else fallback
    except (TypeError, ValueError):
        return fallback


def _day(value) -> Optional[date]:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def received_payments(lead: dict) -> List[dict]:
    """Every payment actually received from this doctor, each with a stable key, oldest first.

    reg-<i>  the i-th entry of registration_payments (money received up front)
    emi-<i>  the i-th instalment of emi_details once it is marked paid (an EMI or a registration balance)
    """
    out = []
    regs = [p for p in _parse(lead.get("registration_payments"), []) if isinstance(p, dict)]
    if not regs and float(lead.get("registration_fees") or 0) > 0:          # older records: one total, no list
        regs = [{"amount": lead.get("registration_fees"), "date": str(lead.get("enrolled_at") or "")[:10]}]
    for i, p in enumerate(regs):
        amount = float(p.get("amount") or 0)
        if amount > 0:
            out.append({"key": f"reg-{i}", "description": "Registration Fee" if len(regs) == 1 else f"Registration Fee (part {i + 1})",
                        "amount_inr": amount, "date": _day(p.get("date")), "method": None})
    emis = [e for e in _parse(lead.get("emi_details"), []) if isinstance(e, dict)]
    n = 0
    for i, e in enumerate(emis):
        if e.get("kind") != "registration":
            n += 1
        if e.get("status") != "paid":
            continue
        amount = float(e.get("paid_amount") or e.get("amount") or 0)
        desc = "Registration Fee (balance)" if e.get("kind") == "registration" else f"{ordinal(n)} Installment Fee"
        out.append({"key": f"emi-{i}", "description": desc, "amount_inr": amount,
                    "date": _day(e.get("paid_date")) or _day(e.get("date")), "method": e.get("method")})
    out.sort(key=lambda p: (p["date"] or date.min, p["key"]))
    return out


def find_payment(lead: dict, key: str) -> dict:
    for p in received_payments(lead):
        if p["key"] == key:
            return p
    raise InvoiceError("That payment was not found, or it is not marked as received yet.")


# -- the PDF -----------------------------------------------------------------

_H = 841.92          # template page height (A4, points); the template measures from the top, reportlab from the bottom


def _y(top_baseline: float) -> float:
    return _H - top_baseline


def _fit(c, text: str, font: str, size: float, width: float, min_size: float = 8.5):
    """The largest size <= `size` at which `text` fits `width` (cut with '...' if even the smallest does not)."""
    from reportlab.pdfbase.pdfmetrics import stringWidth
    while size > min_size and stringWidth(text, font, size) > width:
        size -= 0.5
    if stringWidth(text, font, size) > width:
        while text and stringWidth(text + "...", font, size) > width:
            text = text[:-1]
        text += "..."
    return text, size


def render_pdf(inv: dict) -> bytes:
    """The invoice as PDF bytes. `inv` keys: invoice_no, payment_date, invoice_date (date), received_from, program,
    payment_mode, description, amount, currency."""
    from pypdf import PdfReader, PdfWriter
    from reportlab.lib.colors import HexColor, black
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(595.44, _H))
    c.setFillColor(HexColor("#ee0000"))
    c.setFont("Helvetica-Bold", 17.5)
    c.drawCentredString(309, _y(171.5), "PAYMENT RECEIPT / INVOICE")

    c.setFillColor(black)
    rows = [("Invoice No", inv["invoice_no"]), ("Payment Date", long_date(inv["payment_date"])),
            ("Invoice Date", long_date(inv["invoice_date"])), ("Received From", inv["received_from"]),
            ("Programs", inv["program"]), ("Payment Mode", inv["payment_mode"]), ("Payment Status", "PAID")]
    for i, (label, value) in enumerate(rows):
        base = 218.8 + i * 19.65
        c.setFont("Helvetica-Bold", 12.5)
        c.drawString(45.1, _y(base), label)
        c.setFont("Helvetica", 12.5)
        c.drawString(218, _y(base), ":")
        text, size = _fit(c, str(value or ""), "Helvetica", 12.5, 560 - 226)
        c.setFont("Helvetica", size)
        c.drawString(226, _y(base), text)

    # the table: Description | Qty | Amount | Status
    xs = [45.35, 174.95, 304.55, 434.4, 564.0]
    top, mid, bottom = 377.25, 397.45, 437.25
    c.setLineWidth(0.5)
    for y in (top, mid, bottom):
        c.line(xs[0], _y(y), xs[-1], _y(y))
    for x in xs:
        c.line(x, _y(top), x, _y(bottom))
    c.setFont("Helvetica-Bold", 12.5)
    for x, head in zip(xs, ("Description", "Qty", "Amount", "Status")):
        c.drawString(x + 5.6, _y(391.1), head)
    amount_text = money(inv["amount"], inv["currency"])
    cells = [inv["description"], "1", amount_text, "Received"]
    for x0, x1, value in zip(xs, xs[1:], cells):
        width = x1 - x0 - 10
        lines = simpleSplit(str(value), "Helvetica", 12.5, width)
        size = 12.5
        if len(lines) > 2:
            size = 10.5
            lines = simpleSplit(str(value), "Helvetica", size, width)[:2]
        c.setFont("Helvetica", size)
        for j, line in enumerate(lines[:2]):
            c.drawString(x0 + 5.6, _y(411.3 + j * 15), line)

    c.setFont("Helvetica-Bold", 12.5)
    c.drawString(45.1, _y(470.8), "Total Amount Received")
    c.setFont("Helvetica", 12.5)
    from reportlab.pdfbase.pdfmetrics import stringWidth
    c.drawString(45.1 + stringWidth("Total Amount Received", "Helvetica-Bold", 12.5), _y(470.8), f": {amount_text}")

    for i, line in enumerate(("Authorized by", "MedFellow Academy", "Finance & Admissions Team")):
        c.drawString(45.1, _y(549.3 + i * 19.65), line)
    c.showPage()
    c.save()

    out = PdfWriter(clone_from=TEMPLATE)            # the page must belong to a writer before it can be merged onto
    out.pages[0].merge_page(PdfReader(io.BytesIO(buf.getvalue())).pages[0])
    out.add_metadata({"/Title": f"Payment receipt {inv['invoice_no']}", "/Author": "MedFellow Academy LLP",
                      "/Creator": "MedFellow CRM", "/Producer": "MedFellow CRM"})
    data = io.BytesIO()
    out.write(data)
    return data.getvalue()


def file_name(invoice_no: str, received_from: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9.-]+", "_", f"{invoice_no}_{received_from}").strip("_")
    return f"Invoice_{safe}.pdf"
