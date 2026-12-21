"""Operations -> Clinical Training: status from dates, money per doctor, saving a record."""
from datetime import date
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import clinical_router as cr

TODAY = date(2026, 12, 21)


def test_training_status_follows_dates_unless_set_by_hand():
    s = lambda **r: cr.training_status(r, TODAY)  # noqa: E731
    assert cr.training_status(None, TODAY) == "Not scheduled"
    assert s(start_date="2027-01-01", status="Ongoing") == "Upcoming"
    assert s(start_date="2026-12-01", end_date="2026-12-31", status="Ongoing") == "Ongoing"
    assert s(start_date="2026-11-01", end_date="2026-11-30", status="Ongoing") == "Completed"
    assert s(start_date="2027-01-01", status="On Hold") == "On Hold"


def test_row_has_money_next_due_and_the_current_record():
    lead = {"lead_id": "L1", "full_name": "Dr A", "status": "Enrolled", "actual_revenue": 100, "registration_fees": 20,
            "enrolled_at": "2026-11-05T10:00:00",
            "emi_details": [{"date": "2027-01-10", "amount": 50, "status": "pending"},
                            {"date": "2026-12-01", "amount": 30, "status": "pending"}]}
    records = [{"id": 1, "start_date": "2027-02-01", "status": "Dropped"}, {"id": 2, "start_date": "2027-01-05", "status": "Ongoing"}]
    row = cr.student_row(lead, records, TODAY)
    assert (row["collected"], row["balance"], row["overdue"], row["payment_status"]) == (20, 80, 30, "overdue")
    assert row["next_due"]["date"] == "2026-12-01" and row["next_due"]["status"] == "overdue"
    assert row["enroll_date"] == "2026-11-05" and row["training"]["id"] == 2 and row["training_status"] == "Upcoming"


class Table:
    def __init__(self, log):
        self.log = log

    def select(self, *a): return self
    def eq(self, *a): return self
    def limit(self, *a): return self
    def insert(self, d): self.log.append(d); return self
    def execute(self): return SimpleNamespace(data=list(self.log))


def test_saving_adds_a_record_for_the_doctor_and_refuses_bad_input(monkeypatch):
    log = []
    lead = {"lead_id": "L1", "full_name": "Dr A", "status": "Enrolled", "phone": "9"}
    monkeypatch.setattr(cr.payments, "_get_lead", lambda *a: lead)
    monkeypatch.setattr(cr.supabase_data, "client", SimpleNamespace(table=lambda n: Table(log)), raising=False)
    body = cr.TrainingBody(start_date="2027-01-01", end_date="2027-01-28")
    out = cr.save_training("L1", body, {"full_name": "Ops"})
    assert out["lead_id"] == "L1" and out["full_name"] == "Dr A" and out["start_date"] == "2027-01-01" and out["hospital_id"] is None
    with pytest.raises(HTTPException):
        cr.save_training("L1", cr.TrainingBody(start_date="2027-01-10", end_date="2027-01-01"), {})
    lead["status"] = "Hot"
    with pytest.raises(HTTPException):
        cr.save_training("L1", body, {})
