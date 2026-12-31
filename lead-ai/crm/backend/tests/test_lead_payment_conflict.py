"""PUT /api/leads/{id}: the payment form must not erase payments recorded after it was opened."""

import pytest
from fastapi.testclient import TestClient

import auth
import main
import visibility as vis

BOSS = {"id": 9, "full_name": "Boss", "email": "s@x.in", "role": "Super Admin", "is_active": True, "restrictions": {}}


@pytest.fixture()
def api(monkeypatch):
    lead = {"id": 1, "lead_id": "L1", "full_name": "Dr", "status": "Enrolled", "assigned_to": "Asha",
            "registration_payments": [{"amount": 100, "date": None}], "emi_details": None}
    saved = []

    def update(lead_id, data):
        saved.append(data)
        lead.update(data)
        return dict(lead)
    token = lambda t: type("T", (), {"email": "s@x.in", "role": "Super Admin"})()  # noqa: E731
    monkeypatch.setattr(main, "decode_access_token", token)
    monkeypatch.setattr(auth, "decode_access_token", token)
    sd = main.supabase_data
    monkeypatch.setattr(sd, "get_user_by_email", lambda email, raise_on_error=False: dict(BOSS))
    monkeypatch.setattr(sd, "get_lead_by_id", lambda i: dict(lead))
    monkeypatch.setattr(sd, "get_notes_for_lead", lambda i: [])
    monkeypatch.setattr(sd, "update_lead", update)
    monkeypatch.setattr(sd, "create_activity", lambda **k: None)
    monkeypatch.setattr(main, "rescore_lead_supabase", lambda i: None)
    vis.clear_user_cache()
    main.LEAD_CACHE.clear()
    c = TestClient(main.app, headers={"Authorization": "Bearer t"})
    c.lead, c.saved = lead, saved
    yield c
    main.LEAD_CACHE.clear()


def test_save_is_refused_after_someone_else_recorded_a_payment(api):
    seen = {"registration_payments": [{"amount": 100, "date": None}], "emi_details": None}
    body = {"registration_payments": [{"amount": 100, "date": None}, {"amount": 50, "date": None}], "emi_details": [], "payments_seen": seen}
    assert api.put("/api/leads/L1", json=body).status_code == 200
    assert "payments_seen" not in api.saved[0]
    assert api.put("/api/leads/L1", json=body).status_code == 200          # the same save again
    body["registration_payments"] = [{"amount": 7, "date": None}]
    r = api.put("/api/leads/L1", json=body)
    assert r.status_code == 409 and "Not saved" in r.json()["detail"] and len(api.saved) == 2


def test_fresh_read_skips_the_cache(api):
    api.get("/api/leads/L1")
    api.lead["full_name"] = "New"
    assert api.get("/api/leads/L1").json()["full_name"] == "Dr"
    assert api.get("/api/leads/L1?fresh=true").json()["full_name"] == "New"
