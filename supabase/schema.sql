create table if not exists public.radar_runs (
  id uuid primary key,
  mode text not null,
  profile jsonb not null,
  events jsonb not null,
  failures jsonb not null default '[]'::jsonb,
  retrieved_at timestamptz not null default now()
);

alter table public.radar_runs enable row level security;

create policy "public can read radar runs"
  on public.radar_runs for select
  using (true);

create policy "public can insert radar runs"
  on public.radar_runs for insert
  with check (true);
