"""A family member merged into their full-name record keeps being family (2026-11-28): the merge used to drop the
household mark, so the Hub saw no family at all (Pedro, Rute, Matias and Vicente had been merged into their full
names). Every person a household alias leads to is marked household again.

Revision ID: d2e6a9c4f017
Revises: c7d1e5f9a382
"""
from alembic import op

revision = "d2e6a9c4f017"
down_revision = "c7d1e5f9a382"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE subjects SET household = 1 WHERE household = 0 AND id IN "
               "(SELECT merged_into_id FROM subjects WHERE household = 1 AND merged_into_id IS NOT NULL)")


def downgrade() -> None:
    pass        # which people were family is not recorded anywhere else; leave them so
