"""Page access is the same on the server and on the screens, and really refuses."""

import os
import re

import pytest
from fastapi.testclient import TestClient

import auth
import followups as fu
import main
import page_access as pa

SRC = os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "src", "config")


def user(role, departments=None, grants=None):
    return {"id": 5, "full_name": "U", "email": "u@x.in", "role": role, "is_active": True, "restrictions": {},
            "departments": departments, "page_grants": grants}


def _js(name):
    path = os.path.join(SRC, name)
    if not os.path.exists(path):
        pytest.skip(f"{name} not present")
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def test_python_copy_matches_the_frontend():
    js = _js("departments.js")
    body = js[js.index("export const DEPARTMENTS"):js.index("export const DEPARTMENT_OPTIONS")]
    parts = re.split(r"\n  (\w+): \{", body)[1:]
    assert {k: re.findall(r"key: '(/[^']+)'", v) for k, v in zip(parts[::2], parts[1::2])} == pa.DEPARTMENT_PAGES
    general = js[js.index("export const GENERAL_PAGES"):js.index("export const COUNSELOR_PAGES")]
    assert re.findall(r"key: '(/[^']+)'", general) == pa.GENERAL_PAGES
    for name in ("COUNSELOR_PAGES", "ADMIN_ONLY_PAGES", "COUNSELOR_HIDDEN_PAGES"):
        arr = re.search(rf"export const {name} = \[(.*?)\]", js, re.S).group(1)
        assert re.findall(r"'([^']+)'", arr) == getattr(pa, name), name
    old = js[js.index("export const OLD_PAGES"):js.index("export const DEFAULT_ROLE_DEPARTMENTS")]
    assert dict(re.findall(r"'(/[^']+)':\s*\{ page: '([^']+)'", old)) == pa.OLD_PAGES
    needs = re.search(r"NEEDS_FOLLOW_UP = new Set\(\[(.*?)\]", _js("leadEnums.js"), re.S).group(1)
    assert re.findall(r"'([^']+)'", needs) == fu.UNSCHEDULED_STATUSES


def test_every_department_page_can_be_granted_in_team():
    from schemas import VALID_PAGE_KEYS
    assert {p for pages in pa.DEPARTMENT_PAGES.values() for p in pages} <= VALID_PAGE_KEYS


def test_rules():
    assert "/users" in pa.accessible_pages(user("Super Admin", ["sales"], ["/courses"]))      # never restricted
    counselor = pa.accessible_pages(user("Counselor", ["sales"]))
    assert {"/leads", "/payments", "/lead-update-activity"} <= counselor and not {"/people", "/funnel"} & counselor
    ops = pa.accessible_pages(user("Manager", ["operations"], []))
    assert "/clinical-training" in ops and "/payments" not in ops
    one = pa.accessible_pages(user("Team Leader", ["sales"], ["/cohort-analysis"]))           # an old saved grant
    assert "/funnel" in one and "/leads" not in one
    assert "/payments" in pa.accessible_pages(user("Team Leader"))                            # role default


@pytest.fixture()
def call(monkeypatch):
    who = {}
    token = lambda t: type("T", (), {"email": "u@x.in", "role": "x"})()  # noqa: E731
    monkeypatch.setattr(main, "decode_access_token", token)
    monkeypatch.setattr(auth, "decode_access_token", token)
    monkeypatch.setattr(main.supabase_data, "get_user_by_email", lambda email, raise_on_error=False: dict(who["u"]))
    monkeypatch.setattr(main.supabase_data, "client", object(), raising=False)   # configured, but any query fails
    monkeypatch.setattr(main.rbac, "_all_users", lambda force=False: [who["u"]])
    main.STATS_CACHE.clear()
    c = TestClient(main.app, raise_server_exceptions=False)

    def go(u, path):
        who["u"] = u
        return c.get(path, headers={"Authorization": "Bearer t"})
    go.client = c
    return go


@pytest.mark.parametrize("path", ["/api/payments/enrolled", "/api/clinical-training", "/api/sheets/status",
                                  "/api/leads/reengagement/stats", "/api/employees/performance"])
def test_the_api_of_a_page_refuses_people_without_it(call, path):
    nobody = user("Team Leader", ["administration"])
    assert call(nobody, path).status_code == 403
    assert call(user("Super Admin"), path).status_code != 403


def test_docs_and_metrics_are_not_public(call):
    for path in ("/docs", "/redoc", "/openapi.json", "/metrics"):
        assert call.client.get(path).status_code in (401, 404), path
    assert call(user("Counselor"), "/metrics").status_code == 403
    assert call.client.get("/health").status_code == 200


def test_a_counselor_can_open_their_own_lead_updates(call, monkeypatch):
    assert call(user("Counselor", ["sales"]), "/api/admin/lead-update-activity").status_code != 403


def test_dashboard_revenue_is_the_agreed_fee_and_failures_are_errors(call, monkeypatch):
    now = main.datetime.now(main._IST).isoformat()
    leads = [{"status": "Enrolled", "actual_revenue": 200000, "expected_revenue": 9, "created_at": "2025-01-01T00:00:00",
              "enrolled_at": now, "assigned_to": "U"},
             {"status": "Enrolled", "actual_revenue": 50000, "created_at": "2025-01-01T00:00:00",
              "enrolled_at": "2025-01-02T00:00:00+00:00", "assigned_to": "U"},
             {"status": "Fresh", "actual_revenue": None, "created_at": "2025-01-01T00:00:00", "assigned_to": "U"}]
    seen = []

    def fetch(cols, filters=None, assigned_to_in=None, **k):
        seen.append(assigned_to_in)
        return [r for r in leads if not filters or all(r.get(a) == b for a, b in filters.items())]
    monkeypatch.setattr(main, "_fetch_all_leads", fetch)
    monkeypatch.setattr(main.supabase_data, "get_all_users", lambda: [{"is_active": True}, {"is_active": False}])
    d = call(user("Super Admin"), "/api/admin/stats").json()
    assert (d["total_revenue"], d["revenue_this_month"], d["enrolled"], d["active_users"]) == (250000, 200000, 2, 1)
    trend = call(user("Super Admin"), "/api/admin/revenue-trend?days=30").json()
    assert len(trend) == 30 and trend[-1]["revenue"] == 200000
    call(user("Team Leader"), "/api/admin/stats")
    assert seen[-1] == ["U"]                       # a leader sees their own team only

    monkeypatch.setattr(main.supabase_data, "get_user_by_id", lambda i: user("Counselor"))
    mine = call(user("Counselor"), "/api/users/5/stats").json()
    assert (mine["total_revenue"], mine["enrolled"], mine["total_leads"]) == (250000, 2, 3)
    week = call(user("Counselor"), "/api/users/5/performance?days=7").json()
    assert len(week) == 7 and week[-1]["enrolled"] == 1

    def boom(*a, **k): raise RuntimeError("timeout")
    main.STATS_CACHE.clear()
    monkeypatch.setattr(main, "_fetch_all_leads", boom)
    assert call(user("Super Admin"), "/api/admin/stats").status_code == 503


def test_department_figures_only_for_own_departments(call, monkeypatch):
    import departments_router as dr
    dr._CACHE.clear()
    monkeypatch.setattr(dr, "_all_kpis", lambda: {"sales": {"a": 1}, "finance": {"b": 2}})
    assert call(user("Team Leader", ["sales"]), "/api/departments/kpis").json() == {"sales": {"a": 1}}
    assert call(user("Counselor"), "/api/departments/kpis").json() == {}
    dr._CACHE.clear()


def test_performance_comparison_uses_the_database_function(call, monkeypatch):
    calls = []

    class Client:
        def rpc(self, name, args):
            calls.append((name, args))
            return type("Q", (), {"execute": lambda s: type("R", (), {"data": {"A": {"response_hours": 2.5, "note_gap_days": 4}}})()})()

        def table(self, name):
            raise AssertionError("must not download notes")
    main._PERF_CACHE.clear()
    monkeypatch.setattr(main.supabase_data, "client", Client(), raising=False)
    monkeypatch.setattr(main, "_fetch_all_leads", lambda *a, **k: [
        {"id": 1, "assigned_to": "A", "status": "Enrolled", "primary_objection": None, "created_at": "2026-01-01T00:00:00"}])
    d = call(user("Super Admin"), "/api/counselors/performance-comparison").json()
    assert d["counselors"][0]["avg_response_hours"] == 2.5 and d["counselors"][0]["avg_days_between_notes"] == 4
    assert calls[0][0] == "counselor_touch_stats"
    main._PERF_CACHE.clear()
