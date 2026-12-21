"""Esquema inicial (incremento 1).

Revisión: 0001
Anterior: ninguna
Fecha: 2026-12-21

Idempotente: solo crea las tablas que no existan. Así adopta sin cambios las bases de datos
creadas antes de Alembic con `create_all`. Las fechas usan `sa.DateTime`: en SQLite el DDL
es el mismo que el del tipo `UtcDateTime` de los modelos, y la migración no depende de ellos.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = [
    "audit_event",
    "environment",
    "rov",
    "user_account",
    "configuration",
    "user_session",
    "component",
    "external_load",
]


def _create(
    existing: set[str], name: str, indexes: Sequence[tuple[str, list[str]]], *items: Any
) -> None:
    if name in existing:
        return
    op.create_table(name, *items)
    for index_name, columns in indexes:
        op.create_index(index_name, name, columns, unique=False)


def upgrade() -> None:
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    _create(
        existing,
        "audit_event",
        [
            ("ix_audit_event_at", ["at"]),
            ("ix_audit_event_configuration_id", ["configuration_id"]),
        ],
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("at", sa.DateTime(), nullable=False),
        sa.Column("user", sa.String(length=100), nullable=False),
        sa.Column("entity", sa.String(length=50), nullable=False),
        sa.Column("entity_id", sa.Integer(), nullable=False),
        sa.Column("configuration_id", sa.Integer(), nullable=True),
        sa.Column("action", sa.String(length=20), nullable=False),
        sa.Column("diff", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    _create(
        existing,
        "environment",
        [],
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("water_density_kg_m3", sa.Double(), nullable=False),
        sa.Column("gravity_m_s2", sa.Double(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    _create(
        existing,
        "rov",
        [],
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("rov_type", sa.String(length=100), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("frame_origin_description", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code"),
    )
    _create(
        existing,
        "user_account",
        [],
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("username", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=200), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("last_login_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("username"),
    )
    _create(
        existing,
        "configuration",
        [("ix_configuration_rov_id", ["rov_id"])],
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("rov_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("parent_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=100), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("frozen_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["parent_id"], ["configuration.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["rov_id"], ["rov.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("rov_id", "name"),
    )
    _create(
        existing,
        "user_session",
        [],
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user_account.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    _create(
        existing,
        "component",
        [("ix_component_configuration_id", ["configuration_id"])],
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("configuration_id", sa.Integer(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("category", sa.String(length=50), nullable=False),
        sa.Column("group_name", sa.String(length=100), nullable=False),
        sa.Column("installed", sa.Boolean(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("mass_kg", sa.Double(), nullable=False),
        sa.Column("mass_source", sa.String(length=20), nullable=False),
        sa.Column("mass_sigma_kg", sa.Double(), nullable=True),
        sa.Column("displacement_type", sa.String(length=20), nullable=False),
        sa.Column("volume_m3", sa.Double(), nullable=False),
        sa.Column("volume_source", sa.String(length=20), nullable=False),
        sa.Column("volume_sigma_m3", sa.Double(), nullable=True),
        sa.Column("cg_x_m", sa.Double(), nullable=False),
        sa.Column("cg_y_m", sa.Double(), nullable=False),
        sa.Column("cg_z_m", sa.Double(), nullable=False),
        sa.Column("cb_x_m", sa.Double(), nullable=True),
        sa.Column("cb_y_m", sa.Double(), nullable=True),
        sa.Column("cb_z_m", sa.Double(), nullable=True),
        sa.Column("position_source", sa.String(length=20), nullable=True),
        sa.Column("position_sigma_m", sa.Double(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["configuration_id"], ["configuration.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    _create(
        existing,
        "external_load",
        [("ix_external_load_configuration_id", ["configuration_id"])],
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("configuration_id", sa.Integer(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("force_z_n", sa.Double(), nullable=False),
        sa.Column("x_m", sa.Double(), nullable=False),
        sa.Column("y_m", sa.Double(), nullable=False),
        sa.Column("z_m", sa.Double(), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["configuration_id"], ["configuration.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    for name in reversed(_TABLES):
        op.drop_table(name)
