-- Twicewrit schema. Runs on Supabase as is; the first block only fills in on plain Postgres.
do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'authenticated') then create role authenticated nologin; end if;
  if to_regprocedure('auth.uid()') is null then
    create schema if not exists auth;
    execute $f$ create function auth.uid() returns uuid language sql stable as
      $b$ select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $b$ $f$;
  end if;
end $$;
grant usage on schema public, auth to authenticated;

create table profiles (id uuid primary key, email text not null, full_name text not null default '',
  last_company_id uuid, created_at timestamptz not null default now(), updated_at timestamptz not null default now());
create table companies (id uuid primary key default gen_random_uuid(), name text not null check (length(name) between 1 and 80),
  slug text not null unique check (slug ~ '^[a-z0-9][a-z0-9-]{1,40}$'), industry text not null default '', size text not null default '',
  created_at timestamptz not null default now(), updated_at timestamptz not null default now());
create table company_members (id uuid primary key default gen_random_uuid(), company_id uuid not null references companies on delete cascade,
  user_id uuid not null references profiles, role text not null check (role in ('owner','admin','it_manager','engineer','employee','auditor')),
  engineer_no int, available boolean not null default true, created_at timestamptz not null default now(),
  unique (company_id, user_id), unique (company_id, id), unique (company_id, engineer_no));
create table company_invitations (id uuid primary key default gen_random_uuid(), company_id uuid not null references companies on delete cascade,
  email text not null, role text not null check (role in ('admin','it_manager','engineer','employee','auditor')),
  token_hash text not null unique, invited_by uuid not null references profiles, expires_at timestamptz not null,
  accepted_at timestamptz, revoked_at timestamptz, created_at timestamptz not null default now());
create table departments (id uuid primary key default gen_random_uuid(), company_id uuid not null references companies on delete cascade,
  name text not null, created_at timestamptz not null default now(), unique (company_id, name), unique (company_id, id));
create table tickets (id uuid primary key default gen_random_uuid(), company_id uuid not null references companies on delete cascade,
  number int not null, title text not null, description text not null, category text not null default '', department_id uuid,
  priority text not null check (priority in ('low','medium','high','critical')),
  status text not null check (status in ('open','triaged','assigned','in_progress','waiting_for_user','pending_approval','resolved','closed','reopened')),
  requester text not null, requester_id uuid, assignee_id uuid, sla_due_at timestamptz, lock_version int not null default 1,
  ai_classification jsonb, created_at timestamptz not null default now(), updated_at timestamptz not null default now(),
  unique (company_id, number), unique (company_id, id),
  foreign key (company_id, department_id) references departments (company_id, id),
  foreign key (company_id, assignee_id) references company_members (company_id, id) deferrable initially deferred);
create index on tickets (company_id, status, priority);
create table ticket_comments (id uuid primary key default gen_random_uuid(), company_id uuid not null, ticket_id uuid not null, number int not null,
  author text not null, body text not null, internal boolean not null default false, created_at timestamptz not null default now(),
  unique (company_id, number), foreign key (company_id, ticket_id) references tickets (company_id, id) on delete cascade);
create table ticket_attachments (id uuid primary key default gen_random_uuid(), company_id uuid not null, ticket_id uuid not null,
  storage_path text not null, filename text not null, size_bytes bigint not null, created_at timestamptz not null default now(),
  foreign key (company_id, ticket_id) references tickets (company_id, id) on delete cascade);
create table ticket_history (id uuid primary key default gen_random_uuid(), company_id uuid not null, ticket_id uuid not null,
  actor_id uuid, event text not null, created_at timestamptz not null default now(),
  foreign key (company_id, ticket_id) references tickets (company_id, id) on delete cascade);
create table ticket_assignments (id uuid primary key default gen_random_uuid(), company_id uuid not null, ticket_id uuid not null,
  member_id uuid not null, created_at timestamptz not null default now(),
  foreign key (company_id, ticket_id) references tickets (company_id, id) on delete cascade,
  foreign key (company_id, member_id) references company_members (company_id, id) deferrable initially deferred);
create table oncall_slots (id uuid primary key default gen_random_uuid(), company_id uuid not null references companies on delete cascade, number int not null, member_id uuid not null,
  start_at text not null, end_at text not null, unique (company_id, number),
  foreign key (company_id, member_id) references company_members (company_id, id) deferrable initially deferred);
create table idempotency_keys (company_id uuid not null references companies on delete cascade, key text not null, method text not null,
  args_hash text not null, response text not null, created_at timestamptz not null default now(), primary key (company_id, key));
create table sla_policies (id uuid primary key default gen_random_uuid(), company_id uuid not null references companies on delete cascade,
  priority text not null, hours int not null check (hours > 0), unique (company_id, priority));
create table agent_conversations (id uuid primary key default gen_random_uuid(), company_id uuid not null references companies on delete cascade,
  user_id uuid not null, created_at timestamptz not null default now(), unique (company_id, id));
create table agent_messages (id uuid primary key default gen_random_uuid(), company_id uuid not null, conversation_id uuid not null,
  role text not null, content text not null, created_at timestamptz not null default now(),
  foreign key (company_id, conversation_id) references agent_conversations (company_id, id) on delete cascade);
create table agent_executions (id uuid primary key default gen_random_uuid(), company_id uuid not null references companies on delete cascade,
  user_id uuid not null, task_id text not null, request text not null, status text not null, outcome text, message text not null default '',
  duration_ms int not null default 0, created_at timestamptz not null default now(), unique (company_id, id), unique (company_id, task_id));
create table execution_steps (id uuid primary key default gen_random_uuid(), company_id uuid not null, execution_id uuid not null,
  position int not null, tool text not null, outcome text not null, detail jsonb not null default '{}',
  foreign key (company_id, execution_id) references agent_executions (company_id, id) on delete cascade);
create table verification_contracts (id uuid primary key default gen_random_uuid(), company_id uuid not null references companies on delete cascade,
  tool text not null, enabled boolean not null default true, unique (company_id, tool));
create table verification_results (id uuid primary key default gen_random_uuid(), company_id uuid not null, execution_id uuid not null,
  oracle text not null, postconditions jsonb not null default '{}', created_at timestamptz not null default now(),
  foreign key (company_id, execution_id) references agent_executions (company_id, id) on delete cascade);
create table approval_requests (id uuid primary key default gen_random_uuid(), company_id uuid not null references companies on delete cascade,
  requested_by uuid not null references profiles, method text not null, args jsonb not null, intent jsonb, diff jsonb not null,
  ticket_version text, request_text text not null, risk text not null default 'high',
  status text not null default 'pending' check (status in ('pending','approved','rejected','expired','invalidated','failed')),
  decided_by uuid, expires_at timestamptz not null, created_at timestamptz not null default now());
create table audit_ledger (company_id uuid not null references companies on delete cascade, seq int not null, task_id text not null,
  kind text not null, entry text not null, hash text not null, created_at timestamptz not null default now(), primary key (company_id, seq));
create table notifications (id uuid primary key default gen_random_uuid(), company_id uuid not null references companies on delete cascade,
  user_id uuid not null, body text not null, read_at timestamptz, created_at timestamptz not null default now());
create table company_settings (company_id uuid primary key references companies on delete cascade,
  approval_rules jsonb not null default '["close_critical","book_oncall"]', ai_enabled boolean not null default true,
  updated_at timestamptz not null default now());
create table integrations (id uuid primary key default gen_random_uuid(), company_id uuid not null references companies on delete cascade,
  kind text not null, enabled boolean not null default false, created_at timestamptz not null default now(), unique (company_id, kind));

-- Membership lookup. security definer so policies on company_members do not recurse.
create function tw_role(c uuid) returns text language sql stable security definer set search_path = public as
  $$ select role from company_members where company_id = c and user_id = auth.uid() $$;

-- Row level security: (table, roles that may read, roles that may write)
do $$
declare
  t record; everyone text := 'owner,admin,it_manager,engineer,employee,auditor';
  staff text := 'owner,admin,it_manager,engineer'; managers text := 'owner,admin,it_manager'; admins text := 'owner,admin';
begin
  for t in select * from (values
    ('company_members', everyone, admins), ('company_invitations', admins, admins), ('departments', everyone, admins),
    ('ticket_assignments', staff||',auditor', staff), ('oncall_slots', staff||',auditor', staff),
    ('idempotency_keys', staff, staff), ('sla_policies', everyone, admins), ('agent_conversations', staff||',auditor', staff),
    ('agent_messages', staff||',auditor', staff), ('agent_executions', staff||',auditor', staff), ('execution_steps', staff||',auditor', staff),
    ('verification_contracts', everyone, admins), ('verification_results', staff||',auditor', staff),
    ('approval_requests', staff||',auditor', staff), ('notifications', everyone, staff),
    ('company_settings', everyone, admins), ('integrations', admins, admins)) v(name, readers, writers)
  loop
    execute format('alter table %I enable row level security', t.name);
    execute format('create policy r on %I for select to authenticated using (tw_role(company_id) = any(string_to_array(%L, '','')))', t.name, t.readers);
    execute format('create policy w on %I for all to authenticated using (tw_role(company_id) = any(string_to_array(%L, '',''))) with check (tw_role(company_id) = any(string_to_array(%L, '','')))', t.name, t.writers, t.writers);
    execute format('grant select, insert, update, delete on %I to authenticated', t.name);
  end loop;
end $$;

alter table tickets enable row level security;
create policy r on tickets for select to authenticated using (tw_role(company_id) <> 'employee' or (tw_role(company_id) is not null and requester_id = auth.uid()));
create policy i on tickets for insert to authenticated with check (tw_role(company_id) in ('owner','admin','it_manager','engineer')
  or (tw_role(company_id) = 'employee' and requester_id = auth.uid()));
create policy u on tickets for update to authenticated using (tw_role(company_id) in ('owner','admin','it_manager','engineer')
  or (tw_role(company_id) = 'employee' and requester_id = auth.uid()));
grant select, insert, update on tickets to authenticated;

-- Comments, attachments and history follow their ticket (the subquery is itself under RLS).
do $$ declare n text; begin
  foreach n in array array['ticket_comments','ticket_attachments','ticket_history'] loop
    execute format('alter table %I enable row level security', n);
    execute format('create policy r on %1$I for select to authenticated using (exists (select 1 from tickets x where x.id = %1$I.ticket_id)%2$s)', n,
      case when n = 'ticket_comments' then ' and (not internal or tw_role(company_id) <> ''employee'')' else '' end);
    execute format('create policy i on %1$I for insert to authenticated with check (tw_role(company_id) <> ''auditor'' and exists (select 1 from tickets x where x.id = %1$I.ticket_id)%2$s)', n,
      case when n = 'ticket_comments' then ' and (not internal or tw_role(company_id) <> ''employee'')' else '' end);
    execute format('grant select, insert on %I to authenticated', n);
  end loop;
end $$;

-- The ledger is append-only for application users: no update or delete grant.
alter table audit_ledger enable row level security;
create policy r on audit_ledger for select to authenticated using (tw_role(company_id) in ('owner','admin','it_manager','engineer','auditor'));
create policy i on audit_ledger for insert to authenticated with check (tw_role(company_id) in ('owner','admin','it_manager','engineer','employee'));
grant select, insert on audit_ledger to authenticated;

alter table companies enable row level security;
create policy r on companies for select to authenticated using (tw_role(id) is not null);
create policy u on companies for update to authenticated using (tw_role(id) in ('owner','admin'));
grant select, update on companies to authenticated;
alter table profiles enable row level security;
create policy me on profiles for all to authenticated using (id = auth.uid()) with check (id = auth.uid());
create policy peers on profiles for select to authenticated using (exists (select 1 from company_members m where m.user_id = profiles.id));
grant select, insert, update on profiles to authenticated;

-- No self-promotion, and only owners touch owners.
create function tw_guard_members() returns trigger language plpgsql as $$
begin
  if current_user <> 'authenticated' then return coalesce(new, old); end if;
  if tg_op <> 'DELETE' and new.user_id = auth.uid() and (tg_op = 'INSERT' or new.role <> old.role) then
    raise exception 'you cannot change your own role' using errcode = '42501'; end if;
  if ((tg_op <> 'INSERT' and old.role = 'owner') or (tg_op <> 'DELETE' and new.role = 'owner')) and tw_role(coalesce(new.company_id, old.company_id)) <> 'owner' then
    raise exception 'only an owner can change ownership' using errcode = '42501'; end if;
  return coalesce(new, old);
end $$;
create trigger guard before insert or update or delete on company_members for each row execute function tw_guard_members();

-- The only two ways to gain a membership without already having one.
create function tw_create_company(p_name text, p_slug text) returns uuid language plpgsql security definer set search_path = public as $$
declare c uuid;
begin
  if auth.uid() is null then raise exception 'not signed in' using errcode = '42501'; end if;
  insert into companies (name, slug) values (p_name, p_slug) returning id into c;
  insert into company_members (company_id, user_id, role, engineer_no) values (c, auth.uid(), 'owner', 1);
  insert into company_settings (company_id) values (c);
  insert into sla_policies (company_id, priority, hours) values (c,'critical',4), (c,'high',8), (c,'medium',24), (c,'low',72);
  return c;
end $$;
create function tw_accept_invitation(p_hash text) returns uuid language plpgsql security definer set search_path = public as $$
declare i company_invitations; n int;
begin
  -- single use: the row lock plus accepted_at stops a second redemption
  select * into i from company_invitations where token_hash = p_hash for update;
  if i.id is null or i.accepted_at is not null or i.revoked_at is not null or i.expires_at < now()
     or lower(i.email) <> (select lower(email) from profiles where id = auth.uid()) then
    raise exception 'invitation is not valid' using errcode = '42501'; end if;
  perform pg_advisory_xact_lock(hashtext(i.company_id::text));
  select coalesce(max(engineer_no), 0) + 1 into n from company_members where company_id = i.company_id;
  insert into company_members (company_id, user_id, role, engineer_no)
    values (i.company_id, auth.uid(), i.role, case when i.role in ('admin','it_manager','engineer') then n end)
    on conflict (company_id, user_id) do nothing;
  update company_invitations set accepted_at = now() where id = i.id;
  return i.company_id;
end $$;
revoke execute on function tw_create_company(text, text), tw_accept_invitation(text) from public;
grant execute on function tw_create_company(text, text), tw_accept_invitation(text), tw_role(uuid) to authenticated;

create function tw_next_ticket(c uuid) returns int language sql stable security definer set search_path = public as
  $$ select coalesce(max(number), 0) + 1 from tickets where company_id = c and tw_role(c) is not null $$;
create function tw_next_comment(c uuid) returns int language sql stable security definer set search_path = public as
  $$ select coalesce(max(number), 0) + 1 from ticket_comments where company_id = c and tw_role(c) is not null $$;
grant execute on function tw_next_ticket(uuid), tw_next_comment(uuid) to authenticated;
