"""Ajustes del solver por ROV (puntos de montaje, movibles y objetivo), en JSON.

Revisión: 0002
Anterior: 0001
Fecha: 2026-12-21 15:09:46.338044
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("rov", schema=None) as batch_op:
        batch_op.add_column(sa.Column("solver_settings", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("rov", schema=None) as batch_op:
        batch_op.drop_column("solver_settings")
