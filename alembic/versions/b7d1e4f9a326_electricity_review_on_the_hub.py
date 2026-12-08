"""PLAN step 18h: the electricity review runs on the Hub; it keeps its figures and its workbook copy, no deck link

Revision ID: b7d1e4f9a326
Revises: a5c9e3f7b214
"""
import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "b7d1e4f9a326"
down_revision = "a5c9e3f7b214"
branch_labels = None
depends_on = None

S = sqlmodel.sql.sqltypes.AutoString


def upgrade() -> None:
    with op.batch_alter_table("electricity_reviews") as batch:
        batch.add_column(sa.Column("figures_json", S(), nullable=False, server_default="{}"))
        batch.add_column(sa.Column("workbook_file", S(), nullable=True))
        batch.drop_column("deck_url")
        batch.drop_column("workbook_path")


def downgrade() -> None:
    with op.batch_alter_table("electricity_reviews") as batch:
        batch.add_column(sa.Column("deck_url", S(), nullable=True))
        batch.add_column(sa.Column("workbook_path", S(), nullable=True))
        batch.drop_column("workbook_file")
        batch.drop_column("figures_json")
