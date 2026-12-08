-- Payment receipts / invoices for enrolled doctors. Safe to re-run.

-- One row: how invoice numbers are made (MFA-VS-2026-1203/11 = prefix-year-MMDD/running number)
create table if not exists public.invoice_settings (
    id          integer primary key default 1 check (id = 1),
    prefix      text        not null default 'MFA-VS',
    next_seq    integer     not null default 12 check (next_seq > 0),
    updated_at  timestamptz not null default now()
);
insert into public.invoice_settings (id) values (1) on conflict (id) do nothing;

-- Every invoice ever issued. A number is never reused; a mistake is cancelled and a new invoice issued.
create table if not exists public.invoices (
    id              bigserial primary key,
    invoice_no      text        not null unique,
    seq             integer     not null,
    lead_id         integer     not null,
    lead_ref        text,                          -- the lead's public id (LEAD...)
    payment_key     text        not null,          -- reg-<i> registration payment, emi-<i> paid instalment
    description     text        not null,
    program         text,
    received_from   text        not null,
    payment_date    date        not null,
    invoice_date    date        not null,
    payment_mode    text        not null,
    currency        text        not null,
    amount          numeric(14, 2) not null check (amount > 0),
    amount_inr      numeric(14, 2),
    status          text        not null default 'issued' check (status in ('issued', 'cancelled')),
    cancel_reason   text,
    pdf_path        text,
    sent_to         text,
    sent_at         timestamptz,
    sent_count      integer     not null default 0,
    send_error      text,
    created_by      text,
    created_at      timestamptz not null default now()
);
-- one live invoice per payment (a cancelled one may be replaced)
create unique index if not exists uq_invoices_payment on public.invoices (lead_id, payment_key) where status = 'issued';
create index if not exists idx_invoices_created on public.invoices (created_at desc);

-- Hands out the next running number atomically, so two people issuing at once never get the same number.
create or replace function public.next_invoice_seq() returns integer
language sql as $$
    update public.invoice_settings set next_seq = next_seq + 1, updated_at = now() where id = 1 returning next_seq - 1;
$$;
revoke execute on function public.next_invoice_seq() from public, anon, authenticated;

alter table public.invoice_settings enable row level security;
alter table public.invoices enable row level security;
