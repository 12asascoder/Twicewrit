"""early access requests from the public product page"""

from alembic import op

revision = "0004"
down_revision = "0003"

# Row level security with no policy and no grant: signed-in tenants can never read this list.
SQL = """
create table early_access (email text primary key, name text not null, company text not null default '',
  note text not null default '', created_at timestamptz not null default now());
alter table early_access enable row level security;
revoke all on early_access from authenticated;
"""


def upgrade() -> None:
    op.get_bind().connection.cursor().execute(SQL)
