-- Response time and follow-up rhythm per counselor, worked out in the database.
-- GET /api/counselors/performance-comparison used to download every note and activity (380,000+ rows,
-- minutes). Read-only function + two indexes: no lead, note or payment is changed. Safe to re-run.
create index if not exists idx_notes_lead_created on public.notes (lead_id, created_at);
create index if not exists idx_activities_lead_created on public.activities (lead_id, created_at);

create or replace function public.counselor_touch_stats(
  p_assigned_to text[] default null, p_from timestamp default null, p_to timestamp default null)
returns jsonb
language sql stable security definer set search_path = public
as $$
  with l as (
    select id, coalesce(nullif(assigned_to, ''), 'Unassigned') as who, created_at
    from public.leads
    where (p_assigned_to is null or assigned_to = any(p_assigned_to))
      and (p_from is null or created_at >= p_from) and (p_to is null or created_at <= p_to)
  ),
  n as (select lead_id, min(created_at) f, max(created_at) t, count(*) c
        from public.notes where created_at is not null group by lead_id),
  a as (select lead_id, min(created_at) f
        from public.activities where created_at is not null group by lead_id),
  x as (
    select l.who,
           extract(epoch from least(n.f, a.f) - l.created_at) / 3600 as hrs,
           case when n.c >= 2 then extract(epoch from n.t - n.f) / 86400 / (n.c - 1) end as gap
    from l left join n on n.lead_id = l.id left join a on a.lead_id = l.id
  ),
  g as (select who, round((avg(hrs) filter (where hrs between 0 and 720))::numeric, 1) as h,
               round(avg(gap)::numeric, 1) as d from x group by who)
  select coalesce(jsonb_object_agg(who, jsonb_build_object('response_hours', h, 'note_gap_days', d)), '{}'::jsonb) from g;
$$;
revoke all on function public.counselor_touch_stats(text[], timestamp, timestamp) from public, anon, authenticated;
grant execute on function public.counselor_touch_stats(text[], timestamp, timestamp) to service_role;
