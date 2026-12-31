"""GET /api/audit-logs: right times, whole days in India, and no made-up matches."""

import pytest
from fastapi.testclient import TestClient

import main
import rbac

ROWS = [
    {"id": 2, "lead_id": 7, "activity_type": "payment", "description": "EMI 1 marked paid", "created_by": "A",
     "created_at": "2026-12-30T20:00:00.123456"},
    {"id": 1, "lead_id": 7, "activity_type": "field_update", "description": "x", "created_by": "A", "created_at": None},
]


class Query:
    def __init__(self, log): self.log = log

    def __getattr__(self, name):
        def call(*a, **k):
            self.log.append((name, a, k))
            return self
        return call

    def execute(self):
        return type("R", (), {"data": ROWS, "count": len(ROWS)})


@pytest.fixture()
def get(monkeypatch):
    log = []
    monkeypatch.setattr(main.supabase_data, "client", type("C", (), {"table": lambda self, n: Query(log)})(), raising=False)
    user = {"id": 9, "full_name": "S", "email": "s@x.in", "role": "Super Admin", "is_active": True}
    monkeypatch.setattr(main, "decode_access_token", lambda t: type("T", (), {"email": "s@x.in", "role": "Super Admin"})())
    monkeypatch.setattr(main.supabase_data, "get_user_by_email", lambda email, raise_on_error=False: dict(user))
    for dep in (main.get_current_user, rbac.current_user):
        monkeypatch.setitem(main.app.dependency_overrides, dep, lambda: user)
    c = TestClient(main.app)

    def call(qs=""):
        r = c.get("/api/audit-logs" + qs, headers={"Authorization": "Bearer t"})
        assert r.status_code == 200
        return r.json()
    call.log = log
    return call


def test_times_are_marked_as_utc_and_missing_ones_stay_empty(get):
    logs = get()["logs"]
    assert [x["createdAt"] for x in logs] == ["2026-12-30T20:00:00.123456Z", None]
    assert ("order", ("created_at.desc.nullslast",), {}) in get.log


def test_dates_are_whole_indian_days(get):
    get("?from=2026-12-31&to=2026-12-31")
    assert ("gte", ("created_at", "2026-12-30T18:30:00"), {}) in get.log
    assert ("lt", ("created_at", "2026-12-31T18:30:00"), {}) in get.log


def test_an_action_that_is_not_recorded_matches_nothing(get):
    assert get("?action=login") == {"logs": [], "total": 0, "page": 1, "limit": 50, "pages": 0}


@pytest.mark.parametrize("ts", ["2026-12-30T20:00:00Z", "2026-12-30T20:00:00+00:00"])
def test_a_time_that_has_a_zone_is_left_alone(ts):
    assert main._as_utc(ts) == ts
