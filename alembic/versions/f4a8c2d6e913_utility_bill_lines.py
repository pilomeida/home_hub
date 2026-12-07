"""PLAN step 17/18a: every line and meter reading of a utility bill, and the reading's checks

Revision ID: f4a8c2d6e913
Revises: e3f7b1c5d829
"""
import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "f4a8c2d6e913"
down_revision = "e3f7b1c5d829"
branch_labels = None
depends_on = None

S = sqlmodel.sql.sqltypes.AutoString


def upgrade() -> None:
    with op.batch_alter_table("utility_readings") as b:
        b.add_column(sa.Column("supplier", S(), nullable=True))
        b.add_column(sa.Column("total_ex_vat", sa.Float(), nullable=True))
        b.add_column(sa.Column("total_printed", sa.Float(), nullable=True))
        b.add_column(sa.Column("vs_regulated", sa.Float(), nullable=True))
        b.add_column(sa.Column("check_status", S(), nullable=False, server_default="unchecked"))
        b.add_column(sa.Column("check_reason", S(), nullable=True))
        b.add_column(sa.Column("accepted_by", S(), nullable=True))
        b.add_column(sa.Column("accepted_at", sa.DateTime(), nullable=True))
        b.add_column(sa.Column("reread_requested", sa.Boolean(), nullable=False, server_default=sa.false()))
        b.create_index("ix_utility_readings_check_status", ["check_status"])
    op.create_table(
        "utility_bill_lines",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("reading_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("kind", S(), nullable=False),
        sa.Column("description", S(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=True),
        sa.Column("period_end", sa.Date(), nullable=True),
        sa.Column("quantity", sa.Float(), nullable=True),
        sa.Column("unit", S(), nullable=True),
        sa.Column("unit_price", sa.Float(), nullable=True),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column("vat_rate", sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(["reading_id"], ["utility_readings.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_utility_bill_lines_reading_id", "utility_bill_lines", ["reading_id"])
    op.create_table(
        "utility_meter_readings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("reading_id", sa.Integer(), nullable=False),
        sa.Column("read_on", sa.Date(), nullable=False),
        sa.Column("band", S(), nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("source", S(), nullable=True),
        sa.ForeignKeyConstraint(["reading_id"], ["utility_readings.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_utility_meter_readings_reading_id", "utility_meter_readings", ["reading_id"])


def downgrade() -> None:
    op.drop_index("ix_utility_meter_readings_reading_id", table_name="utility_meter_readings")
    op.drop_table("utility_meter_readings")
    op.drop_index("ix_utility_bill_lines_reading_id", table_name="utility_bill_lines")
    op.drop_table("utility_bill_lines")
    with op.batch_alter_table("utility_readings") as b:
        b.drop_index("ix_utility_readings_check_status")
        for c in ("reread_requested", "accepted_at", "accepted_by", "check_reason", "check_status", "vs_regulated",
                  "total_printed", "total_ex_vat", "supplier"):
            b.drop_column(c)
