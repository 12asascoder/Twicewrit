"""Initial multi-tenant schema with row level security."""

from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None


def upgrade() -> None:
    # exec_driver_sql: the file contains ':' and '%' that must not be read as parameters
    cursor = op.get_bind().connection.cursor()
    cursor.execute((Path(__file__).resolve().parents[2] / "server" / "schema.sql").read_text())
