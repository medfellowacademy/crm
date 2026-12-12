"""Figures for the Leads page that follow EVERY filter: the cards above the table, the count on each quick tab,
and the options (with counts) in the filter lists.

How it stays fast: the filters that narrow the set a lot (dates, search, follow-up, score ...) are applied in the
database through `lead_filters.apply_lead_filters`; the lead rows that remain are read once, as a few light columns,
and kept for a short while. The "pick a value" filters (status, country, course, counselor, source ...) are applied
in memory on those rows, so changing one of them re-counts instantly without asking the database again.

A filter list never hides its own alternatives: the counts in the Country list are worked out with every filter
EXCEPT the Country one, so after picking India you still see how many Saudi Arabia leads your other filters leave.
"""

import contextvars
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from cachetools import TTLCache

import visibility
from lead_filters import TERMINAL_STATUSES, apply_lead_filters

PAGE = 1000
MAX_ROWS = 60000
WORKERS = 8

# the columns read for each lead, in this order
COLUMNS = ("status", "country", "course_interested", "source", "assigned_to", "qualification", "company", "ai_segment",
           "utm_source", "utm_medium", "utm_campaign", "ad_name", "ai_score", "actual_revenue", "follow_up_date", "created_at")
IDX = {c: i for i, c in enumerate(COLUMNS)}

# facet name -> (request parameters that carry its selection, column)
DIMENSIONS = {
    "status": (("status", "status_in"), "status"),
    "country": (("country", "country_in"), "country"),
    "course": (("course_interested",), "course_interested"),
    "source": (("source",), "source"),
    "assigned_to": (("assigned_to", "assigned_to_in"), "assigned_to"),
    "qualification": (("qualification", "qualification_in"), "qualification"),
    "company": (("company", "company_in"), "company"),
    "segment": (("segment", "segment_in"), "ai_segment"),
    "utm_source": (("utm_source",), "utm_source"),
    "utm_medium": (("utm_medium",), "utm_medium"),
    "utm_campaign": (("utm_campaign",), "utm_campaign"),
    "ad_name": (("ad_name",), "ad_name"),
}
DIM_PARAMS = {p for params, _ in DIMENSIONS.values() for p in params}
UNASSIGNED = {"__none__", "__unassigned__", "unassigned"}
QUICK = ("all", "fresh", "hot", "warm", "followup", "today", "followup_today", "overdue")
STATUS_TAB = {"fresh": "fresh", "hot": "hot", "warm": "warm", "followup": "follow up"}
_TERMINAL = {s.casefold() for s in TERMINAL_STATUSES}

_ROWS = TTLCache(maxsize=4, ttl=90)         # light lead rows per set of database-side filters
RESULTS = TTLCache(maxsize=96, ttl=45)      # finished summaries


def clear_cache() -> None:
    _ROWS.clear()
    RESULTS.clear()


# -- reading the rows -------------------------------------------------------------

def _fetch_page(client, filters: dict, offset: int):
    q = client.table("leads").select(",".join(COLUMNS), count="exact")
    q = apply_lead_filters(q, filters).order("id").range(offset, offset + PAGE - 1)
    return q.execute()


def fetch_rows(client, filters: dict) -> List[tuple]:
    """Every lead matching the database-side `filters`, as tuples in COLUMNS order (strings shared to save memory)."""
    first = _fetch_page(client, filters, 0)
    total = int(getattr(first, "count", None) or len(first.data or []))
    batches = [first.data or []]
    offsets = list(range(PAGE, min(total, MAX_ROWS), PAGE))
    if offsets:
        ctx = contextvars.copy_context()           # the per-user "hide unassigned leads" rule must apply in the worker threads too
        with ThreadPoolExecutor(max_workers=min(WORKERS, len(offsets))) as pool:
            batches += [r.data or [] for r in pool.map(lambda o: ctx.copy().run(_fetch_page, client, filters, o), offsets)]
    out = []
    for batch in batches:
        for r in batch:
            out.append(tuple(sys.intern(v) if isinstance(v, str) and i < 12 else v for i, v in enumerate(r.get(c) for c in COLUMNS)))
    return out


def rows_for(client, base_filters: dict) -> List[tuple]:
    key = (visibility.cache_partition(),) + tuple(sorted((k, str(v)) for k, v in base_filters.items() if v not in (None, "", False)))
    rows = _ROWS.get(key)
    if rows is None:
        rows = fetch_rows(client, base_filters)
        _ROWS[key] = rows
    return rows


# -- the in-memory filters --------------------------------------------------------------

def selections(params: Dict[str, Any]) -> Dict[str, set]:
    """{facet: lower-cased wanted values} for the 'pick a value' filters that are set."""
    out = {}
    for name, (keys, _col) in DIMENSIONS.items():
        plain, many = (params.get(keys[0]), params.get(keys[1]) if len(keys) > 1 else None)
        raw = many if (many and not plain) else plain               # same rule the database filter uses
        vals = {v.strip().casefold() for v in str(raw or "").split(",") if v.strip()}
        if vals:
            out[name] = vals
    return out


def database_filters(params: Dict[str, Any]) -> Dict[str, Any]:
    """The filters that are applied in the database: everything except the pick-a-value ones and the quick tab."""
    skip = DIM_PARAMS | {"skip", "limit", "quick", "today_from", "today_to"}
    return {k: v for k, v in params.items() if k not in skip and v not in (None, "", False)}


def _matches(value: Optional[str], wanted: set, name: str) -> bool:
    v = str(value).casefold() if value not in (None, "") else ""          # exactly like the database ilike: no trimming of the stored value
    if name == "assigned_to" and wanted & UNASSIGNED and not v:
        return True
    return v in wanted


def _when(value) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _live(status) -> bool:
    return str(status or "").strip().casefold() not in _TERMINAL


def quick_tabs(row: tuple, now: datetime, today: Tuple[Optional[datetime], Optional[datetime]]) -> Dict[str, bool]:
    """Which quick tabs this lead belongs to."""
    status = str(row[IDX["status"]] or "").strip().casefold()
    due = _when(row[IDX["follow_up_date"]])
    created = _when(row[IDX["created_at"]])
    live = _live(status)
    return {
        "all": True,
        "fresh": status == "fresh", "hot": status == "hot", "warm": status == "warm", "followup": status == "follow up",
        "today": bool(created and created.date() == now.date()),
        "followup_today": bool(due and live and today[0] and today[1] and today[0] <= due <= today[1]),
        "overdue": bool(due and live and due < now),
    }


# -- the answer ----------------------------------------------------------------------------

def summarize(rows: Iterable[tuple], params: Dict[str, Any], now: Optional[datetime] = None) -> Dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    quick = params.get("quick") if params.get("quick") in QUICK else "all"
    today = (_when(params.get("today_from")), _when(params.get("today_to")))
    wanted = selections(params)
    tabs = Counter()
    facets: Dict[str, Counter] = {name: Counter() for name in DIMENSIONS}
    n = hot = warm = enrolled = fup_today = overdue = 0
    score_sum = score_n = 0
    revenue = 0.0

    for row in rows:
        failed = [name for name, w in wanted.items() if not _matches(row[IDX[DIMENSIONS[name][1]]], w, name)]
        if len(failed) > 1:
            continue
        tab = quick_tabs(row, now, today)
        passes_tab = tab[quick]
        if not failed:
            for t, hit in tab.items():                             # the tab counts ignore the tab itself, honour every other filter
                if hit:
                    tabs[t] += 1
        if not passes_tab:
            continue
        if failed:                                                 # fails exactly one pick-a-value filter: counts only in that list
            only = failed[0]
            val = row[IDX[DIMENSIONS[only][1]]]
            key = "__none__" if val in (None, "") else str(val)
            facets[only][key] += 1
            continue
        for name, (_k, col) in DIMENSIONS.items():                 # passes everything: counts in every list
            val = row[IDX[col]]
            facets[name]["__none__" if val in (None, "") else str(val)] += 1
        n += 1
        status = str(row[IDX["status"]] or "").strip().casefold()
        hot += status == "hot"
        warm += status == "warm"
        if status == "enrolled":
            enrolled += 1
            revenue += float(row[IDX["actual_revenue"]] or 0)
        fup_today += tab["followup_today"]
        overdue += tab["overdue"]
        score = row[IDX["ai_score"]]
        if score is not None:
            score_sum += float(score)
            score_n += 1
    return {
        "total": n, "quick": quick,
        "cards": {"hot": hot, "warm": warm, "enrolled": enrolled, "follow_up_today": fup_today, "overdue": overdue,
                  "avg_score": round(score_sum / score_n, 1) if score_n else 0, "revenue": round(revenue)},
        "tabs": {t: tabs.get(t, 0) for t in QUICK},
        "facets": {name: dict(c.most_common()) for name, c in facets.items()},
    }


def build(client, params: Dict[str, Any], scope_names: Optional[List[str]], requested_assignees: Optional[List[str]],
          now: Optional[datetime] = None) -> Dict[str, Any]:
    """The finished summary for one request. `scope_names` is who the caller may see (None = everyone);
    `requested_assignees` is the counselor filter they asked for, already limited to that scope."""
    base = database_filters(params)
    if scope_names is not None:
        base["assigned_to_in"] = ",".join(scope_names)           # the permission limit is always applied in the database
    rows = rows_for(client, base)
    p = dict(params)
    p.pop("assigned_to", None)
    p["assigned_to_in"] = ",".join(requested_assignees) if requested_assignees else None
    return summarize(rows, p, now)
