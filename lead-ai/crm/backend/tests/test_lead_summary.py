"""Leads page figures that follow every filter: cards, tab counts and filter-list options over the WHOLE filtered
set, with the same visibility rules as the list."""

import contextvars
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

import auth
import lead_summary as ls
import main
import visibility

NOW = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
TODAY = {"today_from": "2026-12-12T00:00:00+00:00", "today_to": "2026-12-12T23:59:59+00:00"}


def row(status="Fresh", country="India", course="MD", source="Meta", owner="Asha", score=50, revenue=0, due=None,
        created="2026-12-01T05:00:00", **kw):
    base = dict(status=status, country=country, course_interested=course, source=source, assigned_to=owner, qualification="MBBS",
                company="MED", ai_segment="Warm", utm_source=None, utm_medium=None, utm_campaign=None, ad_name=kw.pop("ad_name", None), ai_score=score,
                actual_revenue=revenue, follow_up_date=due, created_at=created)
    base.update(kw)
    return base


def tup(r):
    return tuple(r[c] for c in ls.COLUMNS)


ROWS = [tup(r) for r in [
    row("Hot", "India", "MD", owner="Asha", score=80, due="2026-12-12T12:00:00+00:00"),                      # follow-up today (later today), hot
    row("Hot", "Saudi Arabia", "MD", owner="Ravi", score=60, due="2026-12-01T08:00:00+00:00"),                # overdue, hot
    row("Warm", "India", "Cardiology", owner="Asha", score=40),
    row("Enrolled", "India", "MD", owner="Asha", score=90, revenue=150000, due="2026-11-01T00:00:00+00:00"),  # terminal: never overdue
    row("Fresh", "Saudi Arabia", "Cardiology", owner=None, score=20, created="2026-12-12T03:00:00"),          # created today, unassigned
    row("Follow Up", "UAE", "MD", owner="Ravi", score=None, due="2026-12-20T08:00:00+00:00"),
]]


def test_cards_cover_every_lead_in_the_set_not_one_page():
    s = ls.summarize(ROWS, dict(TODAY), NOW)
    assert s["total"] == 6
    assert s["cards"] == {"hot": 2, "warm": 1, "enrolled": 1, "follow_up_today": 1, "overdue": 1, "avg_score": 58.0, "revenue": 150000}
    assert s["tabs"] == {"all": 6, "fresh": 1, "hot": 2, "warm": 1, "followup": 1, "today": 1, "followup_today": 1, "overdue": 1}


def test_a_filter_narrows_the_cards_the_tabs_and_the_other_lists():
    s = ls.summarize(ROWS, {**TODAY, "country_in": "India"}, NOW)
    assert s["total"] == 3 and s["cards"]["hot"] == 1 and s["cards"]["enrolled"] == 1 and s["cards"]["revenue"] == 150000
    assert s["tabs"]["hot"] == 1 and s["tabs"]["overdue"] == 0
    assert s["facets"]["course"] == {"MD": 2, "Cardiology": 1}                   # other lists count only what the filter leaves
    assert s["facets"]["status"] == {"Hot": 1, "Warm": 1, "Enrolled": 1}
    # the Country list itself still shows the alternatives, counted with all OTHER filters
    assert s["facets"]["country"] == {"India": 3, "Saudi Arabia": 2, "UAE": 1}


def test_filters_combine_and_a_list_ignores_only_its_own_filter():
    p = {**TODAY, "country_in": "India", "assigned_to_in": "Ravi"}
    s = ls.summarize(ROWS, p, NOW)
    assert s["total"] == 0                                                         # nobody is both India and Ravi
    assert s["facets"]["country"] == {"Saudi Arabia": 1, "UAE": 1}                 # Ravi's leads, by country
    assert s["facets"]["assigned_to"] == {"Asha": 3}                               # India's leads, by counselor
    assert ls.summarize(ROWS, {**TODAY, "assigned_to_in": "__none__"}, NOW)["total"] == 1     # unassigned


def test_quick_tabs_combine_with_the_filters_and_tab_counts_ignore_the_tab_itself():
    s = ls.summarize(ROWS, {**TODAY, "quick": "hot", "country_in": "India"}, NOW)
    assert s["total"] == 1 and s["cards"]["hot"] == 1 and s["cards"]["warm"] == 0
    assert s["tabs"]["warm"] == 1 and s["tabs"]["all"] == 3                       # the other tabs still show their counts
    assert ls.summarize(ROWS, {**TODAY, "quick": "overdue"}, NOW)["total"] == 1
    assert ls.summarize(ROWS, {**TODAY, "quick": "today"}, NOW)["total"] == 1
    both = ls.summarize(ROWS, {**TODAY, "quick": "hot", "status_in": "Warm"}, NOW)
    assert both["total"] == 0                                                      # a status tab ANDs with the Status filter
    assert ls.summarize(ROWS, {"quick": "nonsense"}, NOW)["total"] == 6          # unknown tab = all


def test_status_in_is_ignored_when_a_single_status_is_given_like_the_list_does():
    assert ls.selections({"status": "Hot", "status_in": "Warm"}) == {"status": {"hot"}}
    assert ls.selections({"status_in": "Hot, Warm"}) == {"status": {"hot", "warm"}}
    assert ls.selections({}) == {}


def test_database_filters_keep_the_narrowing_ones_and_drop_the_pick_a_value_ones():
    f = ls.database_filters({"country_in": "India", "created_from": "2026-12-01T00:00:00", "created_to": "2026-12-05T00:00:00",
                             "search": "dr", "quick": "hot", "min_score": "10", "overdue": False, "skip": "50", "limit": "50"})
    assert f == {"created_from": "2026-12-01T00:00:00", "created_to": "2026-12-05T00:00:00", "search": "dr", "min_score": "10"}


# -- reading the rows --------------------------------------------------------------------

class Q:
    def __init__(self, rows, cols):
        self.rows, self.lo, self.hi = list(rows), 0, None

    def select(self, cols, count=None): return self
    def order(self, *a, **k): return self
    def gte(self, c, v): self.rows = [r for r in self.rows if str(r.get(c)) >= str(v)]; return self
    def lte(self, c, v): self.rows = [r for r in self.rows if str(r.get(c)) <= str(v)]; return self
    def ilike(self, c, v):
        self.rows = [r for r in self.rows if str(r.get(c) or "").casefold() == str(v).casefold()]
        return self

    def or_(self, expr):
        names = {p.split(".ilike.")[1].casefold() for p in expr.split(",") if ".ilike." in p}
        self.rows = [r for r in self.rows if str(r.get("assigned_to") or "").casefold() in names]
        return self
    def range(self, a, b): self.lo, self.hi = a, b; return self

    def execute(self):
        if visibility.hide_unassigned_active():
            self.rows = [r for r in self.rows if r.get("assigned_to")]
        data = self.rows[self.lo:self.hi + 1]
        return type("R", (), {"data": data, "count": len(self.rows)})()


class DB:
    def __init__(self, rows):
        self.rows, self.calls = rows, 0

    def table(self, name):
        self.calls += 1
        return Q(self.rows, None)


def many(n):
    return [row(created=f"2026-12-{1 + i % 9:02d}T05:00:00", owner="Asha" if i % 3 else "Ravi") for i in range(n)]


def test_every_page_is_read_and_database_side_filters_apply():
    ls.clear_cache()
    db = DB(many(2300))
    rows = ls.fetch_rows(db, {})
    assert len(rows) == 2300 and db.calls == 3                                     # 3 pages of up to 1000
    narrowed = ls.fetch_rows(db, {"created_from": "2026-12-01T00:00:00", "created_to": "2026-12-03T23:59:59"})
    assert 0 < len(narrowed) < 2300 and all(r[ls.IDX["created_at"]] <= "2026-12-03T23:59:59" for r in narrowed)


def test_the_hide_unassigned_rule_reaches_every_page_even_in_worker_threads():
    ls.clear_cache()
    data = [row(owner=None) for _ in range(1500)] + [row(owner="Asha") for _ in range(1500)]
    visible = ls.fetch_rows(DB(data), {})
    unrestricted = ls.fetch_rows(DB(data), {})
    assert len(unrestricted) == 3000
    token = visibility._hide_unassigned.set(True)
    try:
        ctx_rows = ls.fetch_rows(DB(data), {})
    finally:
        visibility._hide_unassigned.reset(token)
    assert len(visible) == 3000 and len(ctx_rows) == 1500 and all(r[ls.IDX["assigned_to"]] for r in ctx_rows)
    assert isinstance(contextvars.copy_context(), contextvars.Context)


def test_rows_are_kept_briefly_and_not_shared_between_different_rules():
    ls.clear_cache()
    db = DB(many(10))
    ls.rows_for(db, {"search": "x"})
    ls.rows_for(db, {"search": "x"})
    assert db.calls == 1                                                           # second call served from the short-lived cache
    token = visibility._hide_unassigned.set(True)
    try:
        ls.rows_for(db, {"search": "x"})
    finally:
        visibility._hide_unassigned.reset(token)
    assert db.calls == 2                                                           # a user with the restriction never gets the other rows


# -- endpoint ---------------------------------------------------------------------------------

@pytest.fixture()
def api(monkeypatch):
    ls.clear_cache()
    data = [row("Hot", owner="Asha", country="India"), row("Warm", owner="Asha", country="India"),
            row("Hot", owner="Ravi", country="UAE"), row("Fresh", owner=None, country="UAE")]
    for i, r in enumerate(data):
        r["id"] = i + 1
    db = DB(data)
    monkeypatch.setattr(main.supabase_data, "client", db, raising=False)
    me = {"email": "boss@x.in", "full_name": "Boss", "role": "Super Admin"}
    fake = lambda t: type("T", (), {"email": me["email"], "role": me["role"]})()  # noqa: E731
    monkeypatch.setattr(main, "decode_access_token", fake)
    monkeypatch.setattr(auth, "decode_access_token", fake)
    monkeypatch.setattr(main.supabase_data, "get_user_by_email", lambda email, raise_on_error=False: {
        "id": 1, "full_name": me["full_name"], "email": me["email"], "role": me["role"], "is_active": True, "restrictions": {}})
    c = TestClient(main.app)
    c.me, c.db = me, db
    c.get_ = lambda url: c.get(url, headers={"Authorization": "Bearer t"})
    return c


def test_the_summary_route_is_not_mistaken_for_a_lead_id(api):
    r = api.get_("/api/leads/summary")
    assert r.status_code == 200 and r.json()["total"] == 4 and set(r.json()) == {"total", "quick", "cards", "tabs", "facets"}
    assert api.get("/api/leads/summary").status_code == 401


def test_filters_in_the_url_change_the_figures(api):
    s = api.get_("/api/leads/summary?country_in=India&quick=hot").json()
    assert s["total"] == 1 and s["tabs"]["all"] == 2 and s["facets"]["country"] == {"India": 1, "UAE": 1}
    assert api.get_("/api/leads/summary?assigned_to_in=__none__").json()["total"] == 1


def test_a_counselor_only_ever_counts_their_own_leads(api, monkeypatch):
    monkeypatch.setattr(main.supabase_data, "get_user_by_email", lambda email, raise_on_error=False: {
        "id": 2, "full_name": "Asha", "email": "asha@x.in", "role": "Counselor", "is_active": True, "restrictions": {}})
    api.me.update(email="asha@x.in", role="Counselor", full_name="Asha")
    s = api.get_("/api/leads/summary").json()
    assert s["total"] == 2 and set(s["facets"]["assigned_to"]) == {"Asha"}
    # asking for someone else's leads never widens it
    assert api.get_("/api/leads/summary?assigned_to_in=Ravi").json()["total"] == 0
    assert api.get_("/api/leads/summary?assigned_to_in=Ravi,Asha").json()["total"] == 2
