"""PLAN step 18f: the quarterly electricity review, landed on the Hub and acknowledged by the person it is for

Revision ID: a5c9e3f7b214
Revises: f4a8c2d6e913
"""
import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "a5c9e3f7b214"
down_revision = "f4a8c2d6e913"
branch_labels = None
depends_on = None

S = sqlmodel.sql.sqltypes.AutoString


def upgrade() -> None:
    op.create_table(
        "electricity_reviews",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("quarter", S(), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=False),
        sa.Column("landed_at", sa.DateTime(), nullable=False),
        sa.Column("summary", S(), nullable=False),
        sa.Column("deck_url", S(), nullable=True),
        sa.Column("workbook_path", S(), nullable=True),
        sa.Column("for_email", S(), nullable=False),
        sa.Column("acknowledged_by", S(), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_electricity_reviews_quarter", "electricity_reviews", ["quarter"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_electricity_reviews_quarter", table_name="electricity_reviews")
    op.drop_table("electricity_reviews")
