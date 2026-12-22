"""STEP de cada ROV subidos desde la web, con sus reglas y su resultado (incremento 11).

Revisión: 0008
Anterior: 0007
Fecha: 2026-12-22 18:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "step_model",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("rov_id", sa.Integer(), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("uploaded_by", sa.String(length=100), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(), nullable=False),
        sa.Column("cad_model", sa.JSON(), nullable=True),
        sa.Column("rules_text", sa.Text(), nullable=False),
        sa.Column("axes", sa.String(length=20), nullable=False),
        sa.Column("origin_mm", sa.JSON(), nullable=False),
        sa.Column("options", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("result_csv_sha256", sa.String(length=64), nullable=True),
        sa.Column("result_shapes_sha256", sa.String(length=64), nullable=True),
        sa.Column("result_inputs_sha256", sa.String(length=64), nullable=True),
        sa.Column("result_summary", sa.JSON(), nullable=True),
        sa.Column("result_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["rov_id"], ["rov.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("step_model", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_step_model_rov_id"), ["rov_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_step_model_sha256"), ["sha256"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("step_model", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_step_model_sha256"))
        batch_op.drop_index(batch_op.f("ix_step_model_rov_id"))
    op.drop_table("step_model")
