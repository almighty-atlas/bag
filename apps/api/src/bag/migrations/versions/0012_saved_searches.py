"""Saved searches (ADR-0038)."""

from pathlib import Path

from alembic import op

revision = "0012_saved_searches"
down_revision = "0011_token_scopes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    sql = Path(__file__).with_suffix(".sql").read_text()
    op.get_bind().exec_driver_sql(sql)


def downgrade() -> None:
    op.execute("DROP TABLE saved_search")
