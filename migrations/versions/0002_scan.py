"""Asset register, scan findings and scan runs."""

from alembic import op

revision = "0002"
down_revision = "0001"

SQL = """
create table assets (id uuid primary key default gen_random_uuid(), company_id uuid not null references companies on delete cascade,
  name text not null, kind text not null check (kind in ('product','server','console','network','service','licence','process')),
  url text not null default '', owner text not null default '', expires_on date, reviewed_on date, notes text not null default '',
  created_at timestamptz not null default now());
create table findings (id uuid primary key default gen_random_uuid(), company_id uuid not null references companies on delete cascade,
  fingerprint text not null, category text not null, severity text not null check (severity in ('low','medium','high','critical')),
  title text not null, detail text not null,
  status text not null default 'pending' check (status in ('pending','approved','rejected','resolved')),
  ticket_number int, decided_by uuid, first_seen timestamptz not null default now(), last_seen timestamptz not null default now(),
  unique (company_id, fingerprint));
create table scan_runs (id uuid primary key default gen_random_uuid(), company_id uuid not null references companies on delete cascade,
  found int not null, new int not null, created_at timestamptz not null default now());
do $$ declare t text; begin
  foreach t in array array['assets','findings','scan_runs'] loop
    execute format('alter table %I enable row level security', t);
    execute format('create policy r on %I for select to authenticated using (tw_role(company_id) in (''owner'',''admin'',''it_manager'',''auditor''))', t);
    execute format('create policy w on %I for all to authenticated using (tw_role(company_id) in (''owner'',''admin'',''it_manager'')) with check (tw_role(company_id) in (''owner'',''admin'',''it_manager''))', t);
    execute format('grant select, insert, update, delete on %I to authenticated', t);
  end loop;
end $$;
"""


def upgrade() -> None:
    op.get_bind().connection.cursor().execute(SQL)
