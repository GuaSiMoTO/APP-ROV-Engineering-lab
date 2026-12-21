"""Entorno de Alembic. Se usa desde código (`rovlab.db.migrate`), sin alembic.ini: la
conexión llega en `config.attributes["connection"]`."""

from __future__ import annotations

from typing import Any, Literal

from alembic import context

from rovlab.db.models import Base, UtcDateTime

config = context.config
target_metadata = Base.metadata


def _render_item(kind: str, obj: Any, _context: Any) -> str | Literal[False]:
    """Las fechas se escriben como `sa.DateTime()`: en SQLite el DDL es el mismo y las
    migraciones no dependen del código de los modelos."""
    if kind == "type" and isinstance(obj, UtcDateTime):
        return "sa.DateTime()"
    return False


def run_migrations() -> None:
    connection = config.attributes.get("connection")
    if connection is None:
        raise RuntimeError("Usa rovlab.db.migrate: las migraciones necesitan una conexión")
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=True,  # SQLite no admite la mayoría de ALTER TABLE
        compare_type=True,
        render_item=_render_item,
    )
    with context.begin_transaction():
        context.run_migrations()


run_migrations()
