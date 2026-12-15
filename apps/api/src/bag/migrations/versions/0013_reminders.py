"""Wiedervorlage: item.remind_at with a partial index."""

from pathlib import Path

from alembic import op

revision = "0013_reminders"
down_revision = "0012_saved_searches"
branch_labels = None
depends_on = None


def upgrade() -> None:
    sql = Path(__file__).with_suffix(".sql").read_text()
    op.get_bind().exec_driver_sql(sql)


def downgrade() -> None:
    op.execute("DROP INDEX item_reminder_idx")
    op.execute("ALTER TABLE item DROP COLUMN remind_at")
