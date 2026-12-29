"""
Departments hub KPI scoreboard (`/api/departments/*`).

Extracted verbatim from `main.py`. Self-contained: Supabase client + the
authenticated-user dependency only (no request/response model).
"""

from datetime import datetime, timedelta, timezone

from cachetools import TTLCache
from fastapi import APIRouter, Depends

from auth import get_current_user
from supabase_data_layer import supabase_data
from logger_config import logger
from page_access import user_departments

router = APIRouter(prefix="/api/departments", tags=["departments"])

_CACHE = TTLCache(maxsize=1, ttl=60)
_IST = timezone(timedelta(hours=5, minutes=30))


@router.get("/kpis")
def get_department_kpis(current_user: dict = Depends(get_current_user)):
    """KPI scoreboard for the department cards on the hub page: only the caller's own departments."""
    mine = user_departments(current_user)
    if not mine:
        return {}
    kpis = _CACHE.get("kpis")
    if kpis is None:
        kpis = _all_kpis()
        if kpis:
            _CACHE["kpis"] = kpis
    return {k: v for k, v in kpis.items() if k in mine}


def _all_kpis() -> dict:
    now = datetime.now(_IST)
    today_str = now.date().isoformat()
    # created_at is stored in UTC, so the IST day starts 5.5 hours earlier there
    day_utc = datetime.combine(now.date(), datetime.min.time(), tzinfo=_IST).astimezone(timezone.utc)
    today_from = day_utc.strftime("%Y-%m-%dT%H:%M:%S")
    week_start = (day_utc - timedelta(days=now.weekday())).strftime("%Y-%m-%dT%H:%M:%S")

    try:
        # ── Sales ───────────────────────────────────────────────────────────────
        today_q   = supabase_data.client.table('leads').select('id', count='exact').gte('created_at', today_from).execute()
        week_q    = supabase_data.client.table('leads').select('id', count='exact').gte('created_at', week_start).execute()
        total_q   = supabase_data.client.table('leads').select('id', count='exact').execute()
        enrolled_q= supabase_data.client.table('leads').select('id', count='exact').eq('status', 'Enrolled').execute()

        total_leads    = total_q.count   or 0
        enrolled_count = enrolled_q.count or 0
        conv_rate      = round(enrolled_count / max(total_leads, 1) * 100, 1)

        # ── Marketing ───────────────────────────────────────────────────────────
        meta_q    = supabase_data.client.table('leads').select('id', count='exact').in_('source', ['Facebook', 'Instagram']).gte('created_at', week_start).execute()
        website_q = supabase_data.client.table('leads').select('id', count='exact').ilike('source', '%website%').gte('created_at', week_start).execute()

        # ── Finance ─────────────────────────────────────────────────────────────
        # "Collected" is money actually received (registration + EMIs marked paid), worked
        # out by the same rules as the Payments page. It used to be the total FEES of the
        # enrolled students, which counts money not yet received.
        import payments_analytics as _pa
        from payments_router import _fetch_enrolled
        _today = _pa.today_ist()
        _enrolled = _fetch_enrolled()
        _fin = [_pa.finance_for(l, _today) for l in _enrolled]
        booked = sum(f["total"] for f in _fin)
        collected = sum(f["collected"] for f in _fin)
        month_collected = _pa.collections_by_month(_enrolled, _today.strftime("%Y-%m"), 1)[0]["collected"]

        # ── Operations ──────────────────────────────────────────────────────────
        att_q = supabase_data.client.table('attendance').select('status').eq('date', today_str).execute()
        present_today = sum(1 for r in (att_q.data or []) if r.get('status') in ('present', 'late'))

        # ── Administration ──────────────────────────────────────────────────────
        users_q     = supabase_data.client.table('users').select('is_active').execute()
        total_users = len(users_q.data or [])
        active_users= sum(1 for u in (users_q.data or []) if u.get('is_active'))

        return {
            "sales": {
                "leads_today":      today_q.count  or 0,
                "leads_this_week":  week_q.count   or 0,
                "total_enrolled":   enrolled_count,
                "conversion_rate":  conv_rate,
            },
            "marketing": {
                "meta_leads_this_week":    meta_q.count    or 0,
                "website_leads_this_week": website_q.count or 0,
                "new_leads_this_week":     week_q.count    or 0,
            },
            "finance": {
                "total_booked":        round(booked, 2),
                "total_collected":     round(collected, 2),
                "collected_this_month": round(month_collected, 2),
                "enrolled_count":      enrolled_count,
            },
            "operations": {
                "present_today": present_today,
                "total_staff":   total_users,
            },
            "administration": {
                "total_users":  total_users,
                "active_users": active_users,
            },
        }
    except Exception as e:
        logger.error(f"Department KPIs error: {e}")
        return {}
