"""PLAN step 15: what the Hub looked for online for each bought item, and what it found (item_papers)

Revision ID: e3f7b1c5d829
Revises: d2e6a9c4f017
"""
import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "e3f7b1c5d829"
down_revision = "d2e6a9c4f017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "item_papers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("purchase_document_id", sa.Integer(), nullable=False),
        sa.Column("item_name", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("sought", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=True),
        sa.Column("url", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("until", sa.Date(), nullable=True),
        sa.Column("looked_at", sa.DateTime(), nullable=False),
        sa.Column("why", sqlmodel.sql.sqltypes.AutoString(), nullable=False, server_default=""),
        sa.Column("removed_at", sa.DateTime(), nullable=True),
        sa.Column("note", sqlmodel.sql.sqltypes.AutoString(), nullable=False, server_default=""),
        sa.ForeignKeyConstraint(["purchase_document_id"], ["documents.id"]),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_item_papers_purchase_document_id", "item_papers", ["purchase_document_id"])
    op.create_index("ix_item_papers_document_id", "item_papers", ["document_id"])


def downgrade() -> None:
    op.drop_index("ix_item_papers_document_id", table_name="item_papers")
    op.drop_index("ix_item_papers_purchase_document_id", table_name="item_papers")
    op.drop_table("item_papers")
