"""The lead list filters, in one place.

`apply_lead_filters` adds every filter to a Supabase query builder. The lead list (`SupabaseData.get_leads`) and the
lead summary (`lead_summary`) both call it, so the table, the figures above it and the counts on the tabs can never
disagree about what a filter means.
"""

import re
from datetime import datetime
from typing import Any, Dict

# Terminal statuses have no active follow-up cycle - a follow-up date on one of these leads must never show up in
# overdue / due-today / follow-up views. Keep in sync with main.py TERMINAL_STATUSES and the Leads page.
TERMINAL_STATUSES = ("Enrolled", "Junk", "Not Interested", "Dropped", "TMT No Response", "Test Lead")


def _any_of(q, column: str, value: str):
    """Case-insensitive match to one value, or to any of several comma-separated values."""
    if ',' in value:
        parts = [p.strip() for p in value.split(',') if p.strip()]
        return q.or_(','.join([f"{column}.ilike.{p}" for p in parts]))
    return q.ilike(column, value.strip())


def apply_lead_filters(q, f: Dict[str, Any]):
    """Apply the filters in `f` (the same names `GET /api/leads` takes) to the leads query `q`."""
    status, status_in = f.get("status"), f.get("status_in")
    country, country_in = f.get("country"), f.get("country_in")
    segment, segment_in = f.get("segment"), f.get("segment_in")
    assigned_to, assigned_to_in = f.get("assigned_to"), f.get("assigned_to_in")
    course_interested, source = f.get("course_interested"), f.get("source")
    company, company_in = f.get("company"), f.get("company_in")
    qualification, qualification_in = f.get("qualification"), f.get("qualification_in")
    min_score, max_score = f.get("min_score"), f.get("max_score")
    follow_up_from, follow_up_to = f.get("follow_up_from"), f.get("follow_up_to")
    created_today, overdue, search = f.get("created_today", False), f.get("overdue", False), f.get("search")
    created_on, created_after, created_before = f.get("created_on"), f.get("created_after"), f.get("created_before")
    created_from, created_to = f.get("created_from"), f.get("created_to")
    updated_on, updated_after, updated_before = f.get("updated_on"), f.get("updated_after"), f.get("updated_before")
    updated_from, updated_to = f.get("updated_from"), f.get("updated_to")
    adset_name, ad_name, meta_only = f.get("adset_name"), f.get("ad_name"), f.get("meta_only", False)
    utm_source, utm_medium, utm_campaign = f.get("utm_source"), f.get("utm_medium"), f.get("utm_campaign")

    _status = status_in if (status_in and not status) else status
    _country = country_in if (country_in and not country) else country
    _segment = segment_in if (segment_in and not segment) else segment
    _assigned = assigned_to_in if (assigned_to_in and not assigned_to) else assigned_to

    if _status:
        q = _any_of(q, 'status', _status)
    if _country:
        q = _any_of(q, 'country', _country)
    if _segment:
        q = _any_of(q, 'ai_segment', _segment)
    if _assigned:
        _UNASSIGNED = {'__none__', '__unassigned__', 'unassigned'}
        if ',' in _assigned:
            parts = [a.strip() for a in _assigned.split(',') if a.strip()]
            named = [a for a in parts if a.lower() not in _UNASSIGNED]
            wants_null = any(a.lower() in _UNASSIGNED for a in parts)
            or_clauses = ([f"assigned_to.ilike.{a}" for a in named]
                          + (['assigned_to.is.null'] if wants_null else []))
            if or_clauses:
                q = q.or_(','.join(or_clauses))
        elif _assigned.strip().lower() in _UNASSIGNED:
            q = q.is_('assigned_to', 'null')
        else:
            q = q.ilike('assigned_to', _assigned.strip())
    if course_interested:
        q = _any_of(q, 'course_interested', course_interested)
    if source:
        q = _any_of(q, 'source', source)
    _company = company_in if (company_in and not company) else company
    if _company:
        q = _any_of(q, 'company', _company)
    _qualif = qualification_in if (qualification_in and not qualification) else qualification
    if _qualif:
        q = _any_of(q, 'qualification', _qualif)
    if min_score is not None:
        q = q.gte('ai_score', min_score)
    if max_score is not None:
        q = q.lte('ai_score', max_score)
    if follow_up_from:
        q = q.gte('follow_up_date', follow_up_from)
    if follow_up_to:
        q = q.lte('follow_up_date', follow_up_to)
    if (follow_up_from or follow_up_to) and not overdue:
        q = q.not_.in_('status', TERMINAL_STATUSES)
    if created_today:
        today = datetime.utcnow().date().isoformat()
        q = q.gte('created_at', f"{today}T00:00:00").lte('created_at', f"{today}T23:59:59")
    if overdue:
        q = q.lt('follow_up_date', datetime.utcnow().isoformat())
        q = q.not_.in_('status', TERMINAL_STATUSES)
    if search:
        safe_search = re.sub(r"[%_\(\),\"]", "", str(search)).strip()[:100]
        if safe_search:
            q = q.or_(
                f"full_name.ilike.%{safe_search}%,"
                f"email.ilike.%{safe_search}%,"
                f"phone.ilike.%{safe_search}%,"
                f"lead_id.ilike.%{safe_search}%"
            )
    if created_on:
        q = q.gte('created_at', f"{created_on}T00:00:00").lte('created_at', f"{created_on}T23:59:59")
    elif created_from and created_to:
        q = q.gte('created_at', created_from).lte('created_at', created_to)
    elif created_after:
        q = q.gt('created_at', created_after)
    elif created_before:
        q = q.lt('created_at', created_before)
    if updated_on:
        q = q.gte('updated_at', f"{updated_on}T00:00:00").lte('updated_at', f"{updated_on}T23:59:59")
    elif updated_from and updated_to:
        q = q.gte('updated_at', updated_from).lte('updated_at', updated_to)
    elif updated_after:
        q = q.gt('updated_at', updated_after)
    elif updated_before:
        q = q.lt('updated_at', updated_before)
    if adset_name:
        q = q.eq('adset_name', adset_name.strip())
    if ad_name:
        q = _any_of(q, 'ad_name', ad_name)
    if meta_only:
        q = q.not_.is_('meta_lead_id', 'null')
    if utm_source:
        q = _any_of(q, 'utm_source', utm_source)
    if utm_medium:
        q = _any_of(q, 'utm_medium', utm_medium)
    if utm_campaign:
        q = _any_of(q, 'utm_campaign', utm_campaign)
    return q
