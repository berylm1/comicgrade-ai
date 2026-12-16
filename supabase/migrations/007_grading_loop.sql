-- 007_grading_loop.sql
-- The grading data loop: every scan's AI grade is recorded; when a book later
-- comes back from a professional grader, the user records the result; the pair
-- (photos + real grade) is what the grading model is tested and trained on.
--
-- Consent: photos are kept only for users who turn on "Help improve grading"
-- (profiles.training_opt_in, off by default). The AI grade itself is always
-- recorded, because comparing it with real results needs no photos.

-- ------------------------------------------------------------ consent
alter table public.profiles
  add column if not exists training_opt_in boolean not null default false,
  add column if not exists training_opt_in_at timestamptz;

-- ---------------------------------------------------------------- scans
-- One row per call to POST /vision/grade (or per imported licensed photo set).
create table if not exists public.scans (
  id uuid primary key default gen_random_uuid(),
  -- null for licensed / imported data that belongs to no app user
  user_id uuid references public.profiles(id) on delete cascade,
  comic_id uuid references public.comics(id) on delete set null,
  source text not null default 'app' check (source in ('app', 'licensed')),
  -- e.g. 'claude:claude-opus-5-5' or 'mock'; 'unscored' for imported photos
  -- that the accuracy gate grades later (their ai_* columns are then null)
  model text not null,
  ai_grade numeric(3,1) check (ai_grade between 0.5 and 10),
  ai_grade_low numeric(3,1) check (ai_grade_low between 0.5 and 10),
  ai_grade_high numeric(3,1) check (ai_grade_high between 0.5 and 10),
  ai_confidence numeric(3,2) check (ai_confidence between 0 and 1),
  defects jsonb not null default '[]'::jsonb,
  -- {"front": "user/<uid>/<scan>/front.jpg", ...} in the private scan-photos bucket.
  -- Empty unless the user had opted in when scanning (or the data is licensed).
  photos jsonb not null default '{}'::jsonb,
  training_consent boolean not null default false,
  created_at timestamptz not null default now()
);

create index if not exists scans_user_idx on public.scans (user_id, created_at desc);
create index if not exists scans_comic_idx on public.scans (comic_id);

alter table public.scans enable row level security;
create policy "scans_select_own" on public.scans for select using (user_id = auth.uid());

-- --------------------------------------------------------- grade outcomes
-- The real professional grade for a book, entered by its owner (or imported).
create table if not exists public.grade_outcomes (
  id uuid primary key default gen_random_uuid(),
  user_id uuid references public.profiles(id) on delete cascade,
  comic_id uuid references public.comics(id) on delete set null,
  -- the scan whose AI grade this result is compared with (latest scan of the book)
  scan_id uuid references public.scans(id) on delete set null,
  grader text not null check (grader in ('cgc', 'cbcs', 'pgx')),
  grade numeric(3,1) not null check (grade between 0.5 and 10),
  cert_number text,
  graded_on date,
  grader_notes text,
  source text not null default 'user' check (source in ('user', 'licensed')),
  created_at timestamptz not null default now()
);

-- A certificate is recorded once.
create unique index if not exists grade_outcomes_cert_uidx
  on public.grade_outcomes (grader, cert_number) where cert_number is not null;
create index if not exists grade_outcomes_comic_idx on public.grade_outcomes (comic_id);

alter table public.grade_outcomes enable row level security;
create policy "grade_outcomes_select_own" on public.grade_outcomes for select using (user_id = auth.uid());

-- ------------------------------------------------------- private photo bucket
-- Not public: only the server (service role) reads or writes it.
insert into storage.buckets (id, name, public)
values ('scan-photos', 'scan-photos', false)
on conflict (id) do nothing;

-- ----------------------------------------------------------- accuracy runs
-- Nightly aggregate of AI grade vs real grade. Aggregates only: no user data.
create table if not exists public.accuracy_runs (
  id bigint generated always as identity primary key,
  run_at timestamptz not null default now(),
  model text not null,
  n int not null,
  mae numeric(4,2),                -- mean absolute error, in grade points
  within_half numeric(5,4),        -- share of books within +/-0.5 of the real grade
  within_range numeric(5,4),       -- share where the real grade fell inside the AI's range
  bias numeric(4,2)                -- mean (AI - real): positive means the AI grades too high
);

alter table public.accuracy_runs enable row level security;  -- server only

-- Each outcome is compared with its linked scan, or else the book's latest scan
-- made before the outcome was recorded.
create or replace function public.record_accuracy()
returns integer
language sql
security definer
set search_path = public
as $$
  with pairs as (
    select s.model, s.ai_grade, s.ai_grade_low, s.ai_grade_high, o.grade
      from public.grade_outcomes o
      join lateral (
        select * from public.scans s
         where s.ai_grade is not null
           and ((o.scan_id is not null and s.id = o.scan_id)
             or (o.scan_id is null and s.comic_id = o.comic_id and s.created_at <= o.created_at))
         order by s.created_at desc
         limit 1
      ) s on true
  ),
  written as (
    insert into public.accuracy_runs (model, n, mae, within_half, within_range, bias)
    select model,
           count(*),
           round(avg(abs(ai_grade - grade)), 2),
           round(avg(case when abs(ai_grade - grade) <= 0.5 then 1 else 0 end), 4),
           round(avg(case when grade between ai_grade_low and ai_grade_high then 1 else 0 end), 4),
           round(avg(ai_grade - grade), 2)
      from pairs
     group by model
    returning 1
  )
  select count(*)::integer from written;
$$;

revoke all on function public.record_accuracy() from public, anon, authenticated;
grant execute on function public.record_accuracy() to service_role;

-- Nightly at 06:47 UTC, after the 06:17 value snapshots.
create extension if not exists pg_cron with schema extensions;
select cron.schedule('comicgrade-nightly-accuracy', '47 6 * * *', $$select public.record_accuracy()$$);
