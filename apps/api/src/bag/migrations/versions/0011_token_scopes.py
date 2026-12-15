"""Token scopes (capture, read, write) and an optional expiry (ADR-0034)."""

from pathlib import Path

from alembic import op

revision = "0011_token_scopes"
down_revision = "0010_neutral_links"
branch_labels = None
depends_on = None


def upgrade() -> None:
    sql = Path(__file__).with_suffix(".sql").read_text()
    op.get_bind().exec_driver_sql(sql)


def downgrade() -> None:
    # Dropping the columns gives every remaining token full rights again.
    op.execute("ALTER TABLE api_token DROP CONSTRAINT api_token_scopes_known")
    op.execute("ALTER TABLE api_token DROP COLUMN expires_at, DROP COLUMN scopes")
