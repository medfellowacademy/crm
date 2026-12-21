"""CSV upload keeps the company ("Import Satish" sends company=Satish on every row)."""
from types import SimpleNamespace

from fastapi import BackgroundTasks

import main
from schemas import LeadCreate


class Q:
    def __init__(self, log):
        self.log = log

    def update(self, data):
        self.log.append(["update", data])
        return self

    def eq(self, *a):
        self.log[-1].append(("eq",) + a)
        return self

    def is_(self, *a):
        self.log[-1].append(("is",) + a)
        return self

    def execute(self):
        return SimpleNamespace(data=[])


def test_new_leads_get_the_company_and_existing_ones_only_if_blank(monkeypatch):
    created, updates = [], []
    existing = {"id": 7, "lead_id": "OLD1", "assigned_to": "Asha", "status": "Hot"}
    monkeypatch.setattr(main.repeat_leads, "find_canonical_lead",
                        lambda phone, email: (existing, {"matched_on": "phone", "needs_review": False}) if phone == "900" else (None, None))
    monkeypatch.setattr(main.repeat_leads, "record_submission", lambda *a, **k: {"submission_count": 2})
    monkeypatch.setattr(main.repeat_leads, "_fill_blank_fields", lambda *a: None)
    monkeypatch.setattr(main, "_get_counselor_name", lambda r: "Boss")
    monkeypatch.setattr(main.supabase_data, "get_courses", lambda: [])
    monkeypatch.setattr(main.supabase_data, "create_lead", lambda d: created.append(d) or {"id": 1})
    monkeypatch.setattr(main.supabase_data, "create_note", lambda **k: None)
    monkeypatch.setattr(main.supabase_data, "client", SimpleNamespace(table=lambda n: Q(updates)), raising=False)

    out = main.bulk_create_leads([LeadCreate(full_name="New", phone="911", company="Satish", source="Website", country="India", course_interested="MD"),
                                  LeadCreate(full_name="Old", phone="900", company="Satish", source="Website", country="India", course_interested="MD")],
                                 BackgroundTasks(), SimpleNamespace(headers={}))

    assert len(out["results"]["success"]) == 1 and len(out["results"]["repeated"]) == 1
    assert created[0]["company"] == "Satish"
    assert updates == [["update", {"company": "Satish"}, ("eq", "id", 7), ("is", "company", "null")]]
