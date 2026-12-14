"""Accent folding of the extracted text (ADR-0029)."""

from pathlib import Path

from alembic import op

revision = "0009_fold_text"
down_revision = "0008_pinned"
branch_labels = None
depends_on = None


def upgrade() -> None:
    sql = Path(__file__).with_suffix(".sql").read_text()
    op.get_bind().exec_driver_sql(sql)


def downgrade() -> None:
    sql = Path(__file__).with_name("0009_fold_text_down.sql").read_text()
    op.get_bind().exec_driver_sql(sql)
