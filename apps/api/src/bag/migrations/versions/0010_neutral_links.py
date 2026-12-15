"""Neutral item links: no self-links, one related_to row per unordered pair (ADR-0030)."""

from pathlib import Path

from alembic import op

revision = "0010_neutral_links"
down_revision = "0009_fold_text"
branch_labels = None
depends_on = None


def upgrade() -> None:
    sql = Path(__file__).with_suffix(".sql").read_text()
    op.get_bind().exec_driver_sql(sql)


def downgrade() -> None:
    # The links stay; only the constraints and the index go.
    op.execute("DROP INDEX relation_target_idx")
    op.execute("ALTER TABLE relation DROP CONSTRAINT relation_related_to_ordered")
    op.execute("ALTER TABLE relation DROP CONSTRAINT relation_no_self_link")
