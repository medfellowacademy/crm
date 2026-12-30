-- Recordings of the sales contest voice that contain a staff name. Private: only the backend reads them.
-- Safe to run more than once.
create table if not exists public.contest_voice (
  code text primary key,                 -- made from the words, see frontend contest/voice.js
  audio text not null,                   -- mp3, base64
  updated_at timestamptz not null default now()
);
alter table public.contest_voice enable row level security;
revoke all on public.contest_voice from anon, authenticated;
