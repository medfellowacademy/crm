"""Payment receipts / invoices: Super Admin only, the academy's own layout, numbers that never repeat,
one invoice per payment (a resend is the same invoice), and the email carries the PDF."""

import io
from datetime import date

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pypdf import PdfReader

import auth
import email_router
import invoices as iv
import main


# -- wording and numbers ------------------------------------------------------------

def test_wording_matches_the_academys_invoices():
    assert [iv.ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 22, 101)] == ["1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd", "101st"]
    assert iv.long_date(date(2026, 12, 1)) == "1st Dec 2026" and iv.long_date(date(2026, 12, 3)) == "3rd Dec 2026"
    assert iv.invoice_number("MFA-VS", date(2026, 12, 3), 11) == "MFA-VS-2026-1203/11"
    for typed in ("Mahasin Osman", "Dr Mahasin Osman", "dr. Mahasin Osman", "  DR.Mahasin Osman "):
        assert iv.doctor_name(typed) == "Dr. Mahasin Osman"
    assert iv.money(1630, "SAR") == "1,630 SAR" and iv.money(117406, "INR") == "1,17,406 INR"
    assert iv.money(99.5, "USD") == "99.50 USD" and iv.money(500, "INR") == "500 INR" and iv.money(1234567, "INR") == "12,34,567 INR"
    assert "ZAR" in iv.CURRENCIES and iv.default_currency("South Africa") == "ZAR" and iv.money(18500, "ZAR") == "18,500 ZAR"
    assert iv.default_currency("Saudi Arabia") == "SAR" and iv.default_currency("UAE") == "AED" and iv.default_currency(None) == "INR"


LEAD = {"id": 7, "lead_id": "L7", "full_name": "Dr Mahasin", "email": "mahasin@x.sa", "country": "Saudi Arabia",
        "course_interested": "Fellowship in Laparoscopy & Hysteroscopy", "status": "Enrolled", "assigned_to": "Mirza",
        "registration_fees": 65800, "registration_payments": [{"date": "2026-10-02", "amount": 28200}, {"date": "2026-10-12", "amount": 37600}],
        "emi_details": [{"date": "2026-11-10", "amount": 40702, "status": "paid", "paid_date": "2026-11-03", "method": "UPI"},
                        {"date": "2026-11-20", "amount": 5000, "status": "paid", "paid_date": "2026-11-21", "kind": "registration"},
                        {"date": "2026-12-10", "amount": 40702, "status": "paid", "paid_date": "2026-12-01"},
                        {"date": "2027-01-10", "amount": 40796, "status": "pending"}],
        "enrolled_at": "2026-10-02T00:00:00Z"}


def test_every_received_payment_is_listed_with_the_right_description():
    pays = {p["key"]: p for p in iv.received_payments(LEAD)}
    assert set(pays) == {"reg-0", "reg-1", "emi-0", "emi-1", "emi-2"}            # the pending EMI is not a payment
    assert pays["reg-0"]["description"] == "Registration Fee (part 1)" and pays["reg-0"]["amount_inr"] == 28200
    assert pays["emi-0"]["description"] == "1st Installment Fee" and pays["emi-0"]["method"] == "UPI"
    assert pays["emi-1"]["description"] == "Registration Fee (balance)"           # a registration balance is not an EMI
    assert pays["emi-2"]["description"] == "2nd Installment Fee" and pays["emi-2"]["date"] == date(2026, 12, 1)
    old = {"registration_fees": 20000, "enrolled_at": "2026-01-05", "emi_details": None, "registration_payments": None}
    assert iv.received_payments(old)[0]["description"] == "Registration Fee"   # older records with only a total


def test_the_pdf_is_the_template_with_the_values_printed_on_it():
    pdf = iv.render_pdf({"invoice_no": "MFA-VS-2026-1203/11", "payment_date": date(2026, 12, 1), "invoice_date": date(2026, 12, 3),
                         "received_from": "Dr. Mahasin Osman", "program": "Fellowship in Laparoscopy & Hysteroscopy",
                         "payment_mode": "Link Transfer", "description": "2nd Installment Fee", "amount": 1630, "currency": "SAR"})
    reader = PdfReader(io.BytesIO(pdf))
    text = reader.pages[0].extract_text()
    assert len(reader.pages) == 1 and pdf.startswith(b"%PDF")
    for expected in ("PAYMENT RECEIPT / INVOICE", "MFA-VS-2026-1203/11", "1st Dec 2026", "3rd Dec 2026", "Dr. Mahasin Osman",
                     "Laparoscopy & Hysteroscopy", "Link Transfer", "PAID", "2nd Installment Fee", "1,630 SAR",
                     "Finance & Admissions Team"):
        assert expected in text, expected
    for from_template in ("Academy LLP", "ACV", "99850 44993", "Basheer"):        # header/footer come from the academy's template
        assert from_template in text, from_template
    assert "Mahasin Osman 2nd EMI" not in text                                     # nothing of the sample invoice is left


# -- endpoints with a fake database ---------------------------------------------------------

class Q:
    def __init__(self, db, name):
        self.db, self.name, self.op, self.payload = db, name, "select", None
        self.rows = list(db.tables[name])

    def select(self, *a, **k): return self
    def eq(self, c, v): self.rows = [r for r in self.rows if r.get(c) == v]; return self
    def gte(self, c, v): self.rows = [r for r in self.rows if str(r.get(c)) >= v]; return self
    def lt(self, c, v): self.rows = [r for r in self.rows if str(r.get(c)) < v]; return self
    def order(self, c, desc=False): self.rows = sorted(self.rows, key=lambda r: r.get(c) or 0, reverse=desc); return self
    def limit(self, n): self.rows = self.rows[:n]; return self
    def range(self, a, b): self.rows = self.rows[a:b + 1]; return self
    def update(self, vals): self.op, self.payload = "update", vals; return self
    def insert(self, row): self.op, self.payload = "insert", row; return self

    def execute(self):
        t = self.db.tables[self.name]
        if self.op == "insert":
            if self.name == "invoices" and any(r["lead_id"] == self.payload["lead_id"] and r["payment_key"] == self.payload["payment_key"]
                                               and r["status"] == "issued" for r in t):
                raise RuntimeError('duplicate key value violates unique constraint "uq_invoices_payment"')
            if self.name == "invoices" and any(r["invoice_no"] == self.payload["invoice_no"] for r in t):
                raise RuntimeError('duplicate key value violates unique constraint "invoices_invoice_no_key"')
            row = {"id": len(t) + 1, "sent_count": 0, **self.payload}
            t.append(row)
            return type("R", (), {"data": [row]})()
        if self.op == "update":
            for r in self.rows:
                r.update(self.payload)
        return type("R", (), {"data": [dict(r) for r in self.rows]})()


class Storage:
    def __init__(self): self.files = {}
    def from_(self, bucket): return self
    def upload(self, path, data, opts=None): self.files[path] = data
    def download(self, path): return self.files[path]


class DB:
    def __init__(self):
        self.tables = {"leads": [dict(LEAD)], "invoices": [], "invoice_settings": [{"id": 1, "prefix": "MFA-VS", "next_seq": 12}]}
        self.storage = Storage()

    def table(self, name):
        return Q(self, name)



@pytest.fixture()
def api(monkeypatch):
    db = DB()
    monkeypatch.setattr(main.supabase_data, "client", db, raising=False)
    me = {"email": "boss@x.in", "full_name": "Boss", "role": "Super Admin"}
    fake = lambda t: type("T", (), {"email": me["email"], "role": me["role"]})()  # noqa: E731
    monkeypatch.setattr(main, "decode_access_token", fake)
    monkeypatch.setattr(auth, "decode_access_token", fake)
    monkeypatch.setattr(main.supabase_data, "get_user_by_email", lambda email, raise_on_error=False: {
        "id": 1, "full_name": me["full_name"], "email": me["email"], "role": me["role"], "is_active": True, "restrictions": {}})
    sent = []

    def fake_send(actor, lead, subject, body, extra_files=None, **kw):
        if me.get("mail_down"):
            raise HTTPException(status_code=502, detail="The mail server refused your sender address.")
        sent.append({"to": lead["email"], "subject": subject, "body": body, "files": extra_files, "by": actor["email"]})
        return {"success": True, "to": lead["email"], "from": actor["email"]}
    monkeypatch.setattr(email_router, "send_to_lead", fake_send)
    monkeypatch.setattr("invoices_router._today", lambda: date(2026, 12, 3))
    c = TestClient(main.app)
    c.db, c.me, c.sent = db, me, sent
    H = {"Authorization": "Bearer t"}
    c.get_ = lambda url: c.get(url, headers=H)
    c.post_ = lambda url, js=None: c.post(url, json=js or {}, headers=H)
    return c


def body(**kw):
    out = {"lead_id": "L7", "payment_key": "emi-2", "currency": "SAR", "amount": 1630, "payment_mode": "Link Transfer"}
    out.update(kw)
    return out


def test_only_a_super_admin_can_see_preview_or_send_invoices(api):
    for role in ("Manager", "Counselor", "Team Leader"):
        api.me["role"] = role
        assert api.get_("/api/invoices/lead/L7").status_code == 403
        assert api.post_("/api/invoices/send", body()).status_code == 403
        assert api.post_("/api/invoices/preview", body()).status_code == 403
        assert api.get_("/api/invoices/pending").status_code == 403
    assert api.sent == [] and api.db.tables["invoices"] == []
    assert api.get("/api/invoices/pending").status_code == 401


def test_issue_and_send_the_invoice_like_the_sample(api):
    r = api.post_("/api/invoices/send", body())
    assert r.status_code == 200, r.text
    inv = r.json()["invoice"]
    assert inv["invoice_no"] == "MFA-VS-2026-1203/1" and inv["sent_to"] == "mahasin@x.sa" and inv["sent_count"] == 1
    assert (inv["description"], inv["currency"], float(inv["amount"]), inv["payment_date"]) == ("2nd Installment Fee", "SAR", 1630.0, "2026-12-01")
    assert inv["received_from"] == "Dr. Mahasin" and float(inv["amount_inr"]) == 40702
    mail = api.sent[0]
    name, ctype, pdf = mail["files"][0]
    assert ctype == "application/pdf" and name.startswith("Invoice_MFA-VS-2026-1203_1_") and pdf.startswith(b"%PDF")
    assert "1,630 SAR" in mail["body"] and "MFA-VS-2026-1203/1" in mail["subject"]
    assert "MFA-VS-2026-1203/1" in PdfReader(io.BytesIO(pdf)).pages[0].extract_text()
    assert list(api.db.storage.files) == ["invoices/2026/MFA-VS-2026-1203_1.pdf"]
    assert api.db.tables["invoices"][0]["pdf_path"] == "invoices/2026/MFA-VS-2026-1203_1.pdf"


def test_numbers_run_on_and_a_resend_is_the_same_invoice(api):
    first = api.post_("/api/invoices/send", body()).json()["invoice"]["invoice_no"]
    again = api.post_("/api/invoices/send", body(amount=9999, currency="USD")).json()        # edits ignored on a resend
    assert again["resent"] is True and again["invoice"]["invoice_no"] == first and float(again["invoice"]["amount"]) == 1630
    assert len(api.db.tables["invoices"]) == 1 and len(api.sent) == 2
    assert api.sent[0]["files"][0][2] == api.sent[1]["files"][0][2]                         # the very same PDF
    second = api.post_("/api/invoices/send", body(payment_key="emi-0", currency="INR", amount=None)).json()["invoice"]
    assert second["invoice_no"] == "MFA-VS-2026-1203/2" and float(second["amount"]) == 40702   # 2nd invoice of that date
    other_day = api.post_("/api/invoices/send", body(payment_key="reg-0", currency="INR", amount=None, invoice_date="2026-12-02")).json()["invoice"]
    assert other_day["invoice_no"] == "MFA-VS-2026-1202/1"                                     # a new date starts again at /1
    third = api.post_("/api/invoices/send", body(payment_key="reg-1", currency="INR", amount=None)).json()["invoice"]
    assert third["invoice_no"] == "MFA-VS-2026-1203/3"


def test_preview_uses_no_number_and_saves_nothing(api):
    r = api.post_("/api/invoices/preview", body())
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert "MFA-VS-2026-1203/1 (preview)" in PdfReader(io.BytesIO(r.content)).pages[0].extract_text()
    assert api.db.tables["invoices"] == [] and api.sent == []


def test_bad_input_is_refused_before_a_number_is_used(api):
    cases = [body(payment_key="emi-3"),                       # not paid yet
             body(payment_key="emi-9"),                       # does not exist
             body(currency="XXX"), body(amount=None),        # a foreign currency needs the amount received
             body(invoice_date="2027-01-01"),                 # future
             body(invoice_date="2026-11-30"),                 # before the payment date
             body(lead_id="NOPE")]
    codes = [api.post_("/api/invoices/send", c).status_code for c in cases]
    assert codes == [400, 400, 422, 422, 422, 422, 404]
    assert api.db.tables["invoices"] == []
    api.db.tables["leads"][0]["email"] = ""
    assert api.post_("/api/invoices/send", body()).status_code == 400


def test_a_failed_email_keeps_the_invoice_and_says_so(api):
    api.me["mail_down"] = True
    r = api.post_("/api/invoices/send", body())
    assert r.status_code == 502 and "MFA-VS-2026-1203/1 is saved" in r.json()["detail"]
    row = api.db.tables["invoices"][0]
    assert row["status"] == "issued" and row.get("sent_at") is None and "refused" in row["send_error"]
    api.me["mail_down"] = False
    ok = api.post_("/api/invoices/send", body()).json()
    assert ok["resent"] is True and ok["invoice"]["invoice_no"] == "MFA-VS-2026-1203/1"         # same number when it finally goes


def test_lists_settings_cancel_and_download(api):
    pending = api.get_("/api/invoices/pending?days=365").json()["payments"]
    assert {p["payment_key"] for p in pending} == {"reg-0", "reg-1", "emi-0", "emi-1", "emi-2"} and pending[0]["currency"] == "SAR"
    inv = api.post_("/api/invoices/send", body()).json()["invoice"]
    assert "emi-2" not in {p["payment_key"] for p in api.get_("/api/invoices/pending?days=365").json()["payments"]}
    lead = api.get_("/api/invoices/lead/L7").json()
    assert lead["defaults"] == {"currency": "SAR", "received_from": "Dr. Mahasin", "program": LEAD["course_interested"], "country": "Saudi Arabia"}
    assert next(p for p in lead["payments"] if p["key"] == "emi-2")["invoice"]["invoice_no"] == inv["invoice_no"]
    assert [i["invoice_no"] for i in api.get_("/api/invoices/register?month=2026-12").json()["invoices"]] == [inv["invoice_no"]]
    assert api.get_("/api/invoices/register?month=2026-11").json()["invoices"] == []
    dl = api.get_(f"/api/invoices/{inv['id']}/pdf")
    assert dl.status_code == 200 and dl.content.startswith(b"%PDF") and "attachment" in dl.headers["content-disposition"]
    # settings: only the prefix is set by hand; the number after "/" counts that date's invoices
    assert api.put("/api/invoices/settings", json={"prefix": "bad prefix!"}, headers={"Authorization": "Bearer t"}).status_code == 422
    s = api.put("/api/invoices/settings", json={"prefix": "mfa-vs"}, headers={"Authorization": "Bearer t"}).json()
    assert s["prefix"] == "MFA-VS" and s["example"] == "MFA-VS-2026-1203/2" and s["next_today"] == 2
    # cancel a mistake: the number stays used, the corrected invoice gets the next number of that date
    assert api.post_(f"/api/invoices/{inv['id']}/cancel", {"reason": "wrong amount"}).json()["invoice_no"] == inv["invoice_no"]
    assert api.post_(f"/api/invoices/{inv['id']}/cancel", {"reason": "again"}).status_code == 404
    new = api.post_("/api/invoices/send", body(amount=1650)).json()["invoice"]
    assert new["invoice_no"] == "MFA-VS-2026-1203/2" and float(new["amount"]) == 1650


def test_before_the_migration_it_says_what_to_run(api):
    def broken(name):
        if name in ("invoice_settings", "invoices"):
            raise RuntimeError('relation "public.invoice_settings" does not exist')
        return Q(api.db, name)
    api.db.table = broken
    r = api.get_("/api/invoices/lead/L7")
    assert r.status_code == 503 and "20261208_invoices.sql" in r.json()["detail"]
