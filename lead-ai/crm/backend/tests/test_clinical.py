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


def test_fee_warning_only_for_people_about_to_travel_and_checklist_counts():
    lead = {"lead_id": "L1", "status": "Enrolled", "actual_revenue": 100, "registration_fees": 20, "emi_details": []}
    soon = [{"id": 1, "start_date": "2027-01-05", "status": "Ongoing", "checklist": {"visa": True, "passport": True, "stay": False}}]
    row = cr.student_row(lead, soon, TODAY)
    assert row["fee_warning"] == "balance" and row["days_to_start"] == 15 and row["checklist_done"] == 2
    assert cr.student_row(lead, [{"id": 1, "start_date": "2027-06-01", "status": "Ongoing"}], TODAY)["fee_warning"] is None
    assert cr.student_row({**lead, "registration_fees": 100}, soon, TODAY)["fee_warning"] is None
    assert cr.TrainingBody(start_date="2027-01-01", checklist={"visa": 1, "junk": 1}).checklist == {
        "passport": False, "visa": True, "licence": False, "flight": False, "stay": False}


class Students:
    def __init__(self, rows):
        self.rows, self.inserted, self.updated, self._patch = rows, [], [], None

    def table(self, name): return self
    def select(self, *a): return self
    def in_(self, *a): return self
    def order(self, *a): return self
    def gte(self, *a): return self
    def lte(self, *a): return self
    def update(self, d): self._patch = d; return self
    def insert(self, d): self.inserted += d; return self
    def eq(self, c, v):
        if self._patch is not None:
            self.updated.append((v, self._patch))
            self._patch = None
        return self
    def execute(self): return SimpleNamespace(data=list(self.rows))


def test_bulk_updates_open_trainings_adds_the_rest_and_skips_strangers(monkeypatch):
    db = Students([{"id": 5, "lead_id": "A", "start_date": "2027-01-01", "end_date": "2027-01-10", "status": "Ongoing"}])
    monkeypatch.setattr(cr.supabase_data, "client", db, raising=False)
    monkeypatch.setattr(cr.payments, "scoped_enrolled", lambda s: [{"lead_id": "A", "full_name": "Dr A"}, {"lead_id": "B", "full_name": "Dr B"}])
    monkeypatch.setattr(cr.rbac, "lead_scope_names", lambda u: None)
    out = cr.save_many(cr.BulkBody(lead_ids=["A", "B", "Z"], start_date="2027-02-01"), {"full_name": "Ops"})
    assert out == {"saved": 2, "skipped": 1}
    assert db.updated[0][0] == 5 and db.updated[0][1]["end_date"] is None and "hospital_id" not in db.updated[0][1]
    assert [r["lead_id"] for r in db.inserted] == ["B"]


def test_arrival_reminders_have_separate_ids_for_30_and_7_days(monkeypatch):
    db = Students([{"lead_id": "A", "start_date": "2026-12-26", "status": "Ongoing"},
                   {"lead_id": "B", "start_date": "2027-01-15", "status": "Ongoing"},
                   {"lead_id": "C", "start_date": "2026-12-25", "status": "Dropped"}])
    monkeypatch.setattr(cr.supabase_data, "client", db, raising=False)
    monkeypatch.setattr(cr.payments, "scoped_enrolled", lambda s: [{"lead_id": k, "id": i, "full_name": k} for i, k in enumerate("ABC")])
    notes = cr.arrival_notifications(None, TODAY)
    assert [(n["lead_name"], n["type"]) for n in notes] == [("A", "arrival_7"), ("B", "arrival_30")]


def test_hours_log_is_totalled_and_left_alone_when_not_sent(monkeypatch):
    log = []
    monkeypatch.setattr(cr.payments, "_get_lead", lambda *a: {"lead_id": "L1", "full_name": "A", "status": "Enrolled"})
    monkeypatch.setattr(cr.supabase_data, "client", SimpleNamespace(table=lambda n: Table(log)), raising=False)
    cr.save_training("L1", cr.TrainingBody(start_date="2027-01-01", sessions=[{"hours": 6}, {"hours": 2.5}]), {})
    assert log[-1]["completed_hours"] == 8.5
    cr.save_training("L1", cr.TrainingBody(start_date="2027-01-01"), {})
    assert not {"sessions", "completed_hours", "required_hours", "checklist", "branch_label"} & set(log[-1])
