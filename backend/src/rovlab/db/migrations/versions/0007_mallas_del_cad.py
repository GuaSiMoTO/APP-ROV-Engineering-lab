"""Malla del CAD de cada componente para el visor 3D (incremento 9)

Revisión: 0007
Anterior: 0006
Fecha: 2026-12-22
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("component", schema=None) as batch_op:
        batch_op.add_column(sa.Column("mesh_sha256", sa.String(length=64), nullable=True))
    with op.batch_alter_table("catalog_item", schema=None) as batch_op:
        batch_op.add_column(sa.Column("mesh_sha256", sa.String(length=64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("catalog_item", schema=None) as batch_op:
        batch_op.drop_column("mesh_sha256")
    with op.batch_alter_table("component", schema=None) as batch_op:
        batch_op.drop_column("mesh_sha256")
