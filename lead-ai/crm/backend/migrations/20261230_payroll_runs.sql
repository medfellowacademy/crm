-- Payroll by month: check -> review -> lock -> paid.
-- Only adds things. No existing slip, advance, leave balance or attendance row is changed.
-- Idempotent - safe to re-run.

begin;

-- 1. One row per month that has been through the payroll screen.
create table if not exists public.payroll_runs (
    month       text primary key check (month ~ '^\d{4}-(0[1-9]|1[0-2])$'),
    status      text not null default 'open' check (status in ('open', 'locked', 'paid')),
    locked_by   text,
    locked_at   timestamptz,
    paid_by     text,
    paid_on     date,
    paid_method text,
    created_at  timestamptz not null default now()
);

-- 2. What an admin sets for one person in one month, before locking.
create table if not exists public.payroll_adjustments (
    month             text not null,
    user_email        text not null,
    skip              boolean not null default false,   -- not on this month's payroll
    full_attendance   boolean not null default false,   -- does not check in: pay every day
    advance_deduction numeric(12,2),                    -- null = the planned instalments
    allowance         numeric(12,2) not null default 0,
    reimbursement     numeric(12,2) not null default 0,
    note              text,
    updated_by        text,
    updated_at        timestamptz not null default now(),
    primary key (month, user_email)
);

-- 3. Advances recovered bit by bit: what each month's salary took from each advance.
alter table public.salary_advances add column if not exists monthly_amount numeric(12,2);
create table if not exists public.advance_recoveries (
    id          bigint generated always as identity primary key,
    advance_id  integer not null references public.salary_advances(id),
    month       text not null,
    amount      numeric(12,2) not null check (amount > 0),
    created_at  timestamptz not null default now(),
    unique (advance_id, month)
);

-- 4. New figures on a slip. Half days need decimals (1 stays 1, 0.5 becomes possible).
alter table public.salary_slips add column if not exists half_days         integer not null default 0;
alter table public.salary_slips add column if not exists days_not_employed integer not null default 0;
alter table public.salary_slips add column if not exists allowance         numeric(12,2) not null default 0;
alter table public.salary_slips add column if not exists reimbursement     numeric(12,2) not null default 0;
alter table public.salary_slips add column if not exists from_run          boolean not null default false;
alter table public.salary_slips alter column days_absent         type numeric(5,1);
alter table public.salary_slips alter column effective_absent    type numeric(5,1);
alter table public.salary_slips alter column paid_leaves_allowed type numeric(5,1);

-- 5. Who marked a day by hand (empty = the person's own check-in).
alter table public.attendance add column if not exists marked_by text;
alter table public.attendance add column if not exists marked_at timestamptz;

-- 6. Salary tables: only the CRM server may read them.
alter table public.payroll_runs        enable row level security;
alter table public.payroll_adjustments enable row level security;
alter table public.advance_recoveries  enable row level security;
alter table public.salary_slips        enable row level security;
alter table public.salary_advances     enable row level security;
alter table public.leave_balances      enable row level security;
revoke all on public.payroll_runs, public.payroll_adjustments, public.advance_recoveries,
              public.salary_slips, public.salary_advances, public.leave_balances from anon, authenticated;

-- 7. Lock a month: slips, leave and advance recoveries are saved together or not at all.
create or replace function public.payroll_lock(p_month text, p_by text, p_slips jsonb, p_leaves jsonb, p_recoveries jsonb)
returns void language plpgsql set search_path = public as $$
declare s text;
begin
    insert into payroll_runs (month) values (p_month) on conflict (month) do nothing;
    select status into s from payroll_runs where month = p_month for update;
    if s <> 'open' then raise exception 'PAYROLL_NOT_OPEN'; end if;
    if exists (select 1 from salary_slips where month = p_month and not from_run) then
        raise exception 'PAYROLL_SLIPS_EXIST';
    end if;

    -- a month that was reopened is saved afresh
    delete from salary_slips   where month = p_month and from_run;
    delete from leave_balances where month = p_month;
    update salary_advances set status = 'pending'
     where id in (select advance_id from advance_recoveries where month = p_month);
    delete from advance_recoveries where month = p_month;

    insert into salary_slips (user_email, user_name, month, gross_salary, working_days, days_present, days_late, days_left_early,
        days_absent, half_days, days_not_employed, paid_festival_days, paid_leaves_allowed, effective_absent,
        late_deduction_per_day, late_deduction_total, absent_deduction, advance_deduction, total_deduction,
        allowance, reimbursement, leave_opening, leaves_used, leave_closing, leave_payout_days, leave_payout_amt,
        incentive_amount, net_salary, notes, generated_by, from_run)
    select x.user_email, x.user_name, p_month, x.gross_salary, x.working_days, x.days_present, x.days_late, x.days_left_early,
        x.days_absent, x.half_days, x.days_not_employed, x.paid_festival_days, x.leaves_used, x.effective_absent,
        0, 0, x.absent_deduction, x.advance_deduction, x.total_deduction,
        x.allowance, x.reimbursement, x.leave_opening, x.leaves_used, x.leave_closing, x.leave_payout_days, x.leave_payout_amt,
        0, x.net_salary, x.notes, p_by, true
    from jsonb_to_recordset(p_slips) as x(user_email text, user_name text, gross_salary numeric, working_days int, days_present int,
        days_late int, days_left_early int, days_absent numeric, half_days int, days_not_employed int, paid_festival_days int,
        effective_absent numeric, absent_deduction numeric, advance_deduction numeric, total_deduction numeric, allowance numeric,
        reimbursement numeric, leave_opening numeric, leaves_used numeric, leave_closing numeric, leave_payout_days numeric,
        leave_payout_amt numeric, net_salary numeric, notes text);

    insert into leave_balances (user_email, user_name, month, opening_balance, accrued, used, closing_balance, payout_days, payout_amount, updated_by)
    select x.user_email, x.user_name, p_month, x.opening, 1, x.used, x.closing, x.payout_days, x.payout_amount, p_by
    from jsonb_to_recordset(p_leaves) as x(user_email text, user_name text, opening numeric, used numeric, closing numeric,
        payout_days numeric, payout_amount numeric);

    insert into advance_recoveries (advance_id, month, amount)
    select x.advance_id, p_month, x.amount from jsonb_to_recordset(p_recoveries) as x(advance_id int, amount numeric);
    if exists (select 1 from salary_advances a join advance_recoveries r on r.advance_id = a.id
               where a.id in (select advance_id from advance_recoveries where month = p_month)
               group by a.id, a.amount having sum(r.amount) > a.amount) then
        raise exception 'PAYROLL_ADVANCE_OVER';
    end if;
    update salary_advances a set status = 'deducted'
     where a.id in (select advance_id from advance_recoveries where month = p_month)
       and (select sum(r.amount) from advance_recoveries r where r.advance_id = a.id) >= a.amount;

    update payroll_runs set status = 'locked', locked_by = p_by, locked_at = now() where month = p_month;
end $$;
revoke all on function public.payroll_lock(text, text, jsonb, jsonb, jsonb) from public, anon, authenticated;
grant execute on function public.payroll_lock(text, text, jsonb, jsonb, jsonb) to service_role;

commit;
