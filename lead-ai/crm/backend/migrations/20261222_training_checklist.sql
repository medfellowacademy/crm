-- Clinical Training joining checklist. Applied to Supabase 2026-12-21.
alter table public.hospital_students add column if not exists checklist jsonb not null default '{}'::jsonb;
