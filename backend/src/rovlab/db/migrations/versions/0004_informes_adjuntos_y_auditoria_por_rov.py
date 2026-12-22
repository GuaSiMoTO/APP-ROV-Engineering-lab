"""Informes (report), adjuntos de ensayo (attachment) y rov_id en la auditoría, incremento 4.

Los eventos de auditoría que ya existían reciben el ROV a partir de su configuración (si
sigue existiendo) o de la propia fila del ROV.

Revisión: 0004
Anterior: 0003
Fecha: 2026-12-22 09:02:42.158457
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "attachment",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("test_session_id", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("mime", sa.String(length=100), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("caption", sa.Text(), nullable=False),
        sa.Column("uploaded_by", sa.String(length=100), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["test_session_id"], ["test_session.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("attachment", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_attachment_sha256"), ["sha256"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_attachment_test_session_id"), ["test_session_id"], unique=False
        )

    op.create_table(
        "report",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("rov_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("configuration_id", sa.Integer(), nullable=True),
        sa.Column("test_session_id", sa.Integer(), nullable=True),
        sa.Column("engine_version", sa.String(length=20), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("attachment_sha256s", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(length=100), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["configuration_id"], ["configuration.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["rov_id"], ["rov.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["test_session_id"], ["test_session.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("report", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_report_configuration_id"), ["configuration_id"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_report_rov_id"), ["rov_id"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_report_test_session_id"), ["test_session_id"], unique=False
        )

    with op.batch_alter_table("audit_event", schema=None) as batch_op:
        batch_op.add_column(sa.Column("rov_id", sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f("ix_audit_event_rov_id"), ["rov_id"], unique=False)

    op.execute("UPDATE audit_event SET rov_id = entity_id WHERE entity = 'rov'")
    op.execute(
        "UPDATE audit_event SET rov_id = (SELECT c.rov_id FROM configuration c "
        "WHERE c.id = audit_event.configuration_id) "
        "WHERE rov_id IS NULL AND configuration_id IS NOT NULL"
    )


def downgrade() -> None:
    with op.batch_alter_table("audit_event", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_audit_event_rov_id"))
        batch_op.drop_column("rov_id")

    with op.batch_alter_table("report", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_report_test_session_id"))
        batch_op.drop_index(batch_op.f("ix_report_rov_id"))
        batch_op.drop_index(batch_op.f("ix_report_configuration_id"))

    op.drop_table("report")
    with op.batch_alter_table("attachment", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_attachment_test_session_id"))
        batch_op.drop_index(batch_op.f("ix_attachment_sha256"))

    op.drop_table("attachment")
