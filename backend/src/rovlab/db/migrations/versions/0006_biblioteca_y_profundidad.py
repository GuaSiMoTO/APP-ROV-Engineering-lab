"""Biblioteca de componentes y materiales, curvas de compresión y profundidad de trabajo
(incremento 6)

Revisión: 0006
Anterior: 0005
Fecha: 2026-12-22
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Materiales iniciales: valores típicos de tablas, para cambiarlos por los del taller.
_MATERIALS = (
    (
        "PLA impreso (100 % de relleno)",
        1240.0,
        "solid",
        "estimated",
        "Densidad típica del PLA; la pieza impresa puede ser algo menor. Pesa una probeta.",
    ),
    (
        "Espuma sintáctica R-3318",
        288.0,
        "foam",
        "manufacturer",
        "Subsea Buoyancy Foam R-3318. Pide al fabricante la curva de compresión.",
    ),
    ("Aluminio 6061", 2700.0, "solid", "estimated", "Valor de tablas"),
    ("Acero inoxidable 316", 8000.0, "solid", "estimated", "Valor de tablas"),
    ("Latón", 8500.0, "solid", "estimated", "Valor de tablas"),
    ("Plomo", 11340.0, "ballast", "estimated", "Valor de tablas"),
    ("PMMA (metacrilato)", 1190.0, "solid", "estimated", "Valor de tablas"),
    ("POM (Delrin)", 1410.0, "solid", "estimated", "Valor de tablas"),
)


def upgrade() -> None:
    with op.batch_alter_table("component", schema=None) as batch_op:
        batch_op.add_column(sa.Column("compression", sa.JSON(), nullable=True))
    with op.batch_alter_table("rov", schema=None) as batch_op:
        batch_op.add_column(sa.Column("working_depth_m", sa.Double(), nullable=True))

    op.create_table(
        "catalog_item",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("category", sa.String(length=50), nullable=False),
        sa.Column("group_name", sa.String(length=100), nullable=False),
        sa.Column("displacement_type", sa.String(length=20), nullable=False),
        sa.Column("mass_kg", sa.Double(), nullable=False),
        sa.Column("mass_source", sa.String(length=20), nullable=False),
        sa.Column("mass_sigma_kg", sa.Double(), nullable=True),
        sa.Column("volume_m3", sa.Double(), nullable=False),
        sa.Column("volume_source", sa.String(length=20), nullable=False),
        sa.Column("volume_sigma_m3", sa.Double(), nullable=True),
        sa.Column("cb_offset_x_m", sa.Double(), nullable=True),
        sa.Column("cb_offset_y_m", sa.Double(), nullable=True),
        sa.Column("cb_offset_z_m", sa.Double(), nullable=True),
        sa.Column("compression", sa.JSON(), nullable=True),
        sa.Column("shape_sha256", sa.String(length=64), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=100), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    material = op.create_table(
        "material",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("density_kg_m3", sa.Double(), nullable=False),
        sa.Column("displacement_type", sa.String(length=20), nullable=False),
        sa.Column("density_source", sa.String(length=20), nullable=False),
        sa.Column("compression", sa.JSON(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    now = datetime.now(UTC).replace(tzinfo=None)
    op.bulk_insert(
        material,
        [
            {
                "name": name,
                "density_kg_m3": rho,
                "displacement_type": kind,
                "density_source": source,
                "compression": None,
                "notes": notes,
                "updated_at": now,
            }
            for name, rho, kind, source, notes in _MATERIALS
        ],
    )


def downgrade() -> None:
    op.drop_table("material")
    op.drop_table("catalog_item")
    with op.batch_alter_table("rov", schema=None) as batch_op:
        batch_op.drop_column("working_depth_m")
    with op.batch_alter_table("component", schema=None) as batch_op:
        batch_op.drop_column("compression")
