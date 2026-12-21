-- Clinical Training: the dates are often known before the hospital is decided.
-- Applied to Supabase 2026-12-21.
alter table public.hospital_students alter column hospital_id drop not null;
