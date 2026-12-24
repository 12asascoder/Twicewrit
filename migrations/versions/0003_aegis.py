"""AEGIS: protected applications, versioned policies, decision events, incidents, blocks."""

from alembic import op

revision = "0003"
down_revision = "0002"

SQL = """
create table aegis_apps (id uuid primary key default gen_random_uuid(), company_id uuid not null references companies on delete cascade,
  name text not null, environment text not null check (environment in ('development','staging','production')), origin_url text not null,
  key_hash text not null unique, status jsonb not null default '{}', last_seen_at timestamptz, created_at timestamptz not null default now(),
  unique (company_id, name), unique (company_id, id));
create table aegis_policies (company_id uuid not null, app_id uuid not null, version int not null, config jsonb not null,
  note text not null default '', created_by uuid not null references profiles, created_at timestamptz not null default now(),
  primary key (app_id, version), foreign key (company_id, app_id) references aegis_apps (company_id, id) on delete cascade);
create table aegis_events (company_id uuid not null, app_id uuid not null, decision text not null, ts timestamptz not null,
  kind text not null default 'traffic', client text not null default '', method text not null default '', route text not null default '',
  score int not null default 0, action text not null default '', enforced boolean not null default false, destination text not null default '',
  status int, latency_ms real, reasons jsonb not null default '[]', signals jsonb not null default '[]', policy_version int not null default 0,
  credentials boolean not null default false, simulated boolean not null default false, primary key (app_id, decision),
  foreign key (company_id, app_id) references aegis_apps (company_id, id) on delete cascade);
create index on aegis_events (company_id, ts desc);
create table aegis_incidents (id uuid primary key default gen_random_uuid(), company_id uuid not null, app_id uuid not null, client text not null,
  title text not null, severity text not null, status text not null default 'open' check (status in ('open','assigned','resolved')),
  assignee_id uuid references profiles, note text not null default '', events int not null default 0, simulated boolean not null default false,
  first_seen timestamptz not null default now(), last_seen timestamptz not null default now(),
  foreign key (company_id, app_id) references aegis_apps (company_id, id) on delete cascade);
create unique index aegis_one_open_incident on aegis_incidents (app_id, client) where status <> 'resolved';
create table aegis_blocks (company_id uuid not null, app_id uuid not null, client text not null, until timestamptz not null,
  created_by uuid not null references profiles, created_at timestamptz not null default now(), primary key (app_id, client),
  foreign key (company_id, app_id) references aegis_apps (company_id, id) on delete cascade);
create table aegis_audit (id bigserial primary key, company_id uuid not null references companies on delete cascade, actor_id uuid not null,
  action text not null, detail text not null, created_at timestamptz not null default now());
do $$ declare t text; begin
  foreach t in array array['aegis_apps','aegis_policies','aegis_events','aegis_incidents','aegis_blocks','aegis_audit'] loop
    execute format('alter table %I enable row level security', t);
    execute format('create policy r on %I for select to authenticated using (tw_role(company_id) in (''owner'',''admin'',''it_manager'',''auditor''))', t);
    execute format('create policy w on %I for all to authenticated using (tw_role(company_id) in (''owner'',''admin'')) with check (tw_role(company_id) in (''owner'',''admin''))', t);
    execute format('grant select, insert, update, delete on %I to authenticated', t);
  end loop;
end $$;
revoke update, delete on aegis_audit from authenticated;
revoke insert, update, delete on aegis_events from authenticated;
grant usage on sequence aegis_audit_id_seq to authenticated;
"""


def upgrade() -> None:
    op.get_bind().connection.cursor().execute(SQL)
