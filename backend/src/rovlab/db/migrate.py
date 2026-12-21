"""Migraciones del esquema con Alembic, desde código (sin alembic.ini).

`upgrade_to_head` se llama al arrancar: si la base de datos tiene datos y le faltan
migraciones, primero hace una copia de seguridad `antes-de-migrar`.
"""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, inspect

from rovlab.db.backup import BEFORE_MIGRATION, backup_database

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
log = logging.getLogger("rovlab")


def alembic_config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    return config


def head_revision() -> str:
    head = ScriptDirectory.from_config(alembic_config()).get_current_head()
    assert head is not None
    return head


def known_revisions() -> set[str]:
    return {rev.revision for rev in ScriptDirectory.from_config(alembic_config()).walk_revisions()}


def current_revision(engine: Engine) -> str | None:
    with engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def database_file(engine: Engine) -> Path | None:
    name = engine.url.database
    return Path(name) if name and name != ":memory:" else None


def upgrade_to_head(engine: Engine, backup_dir: Path | None = None) -> None:
    """Aplica las migraciones pendientes (copia previa si hay datos y `backup_dir`)."""
    head = head_revision()
    current = current_revision(engine)
    if current == head:
        return
    if current is not None and current not in known_revisions():
        raise RuntimeError(
            f"La base de datos es de una versión más nueva de la aplicación (esquema {current})"
        )
    with engine.connect() as conn:
        has_tables = bool(inspect(conn).get_table_names())
    db_file = database_file(engine)
    if has_tables and backup_dir is not None and db_file is not None:
        copy = backup_database(db_file, backup_dir, BEFORE_MIGRATION)
        log.info("Copia antes de migrar el esquema: %s", copy.path)
    config = alembic_config()
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "head")
    log.info("Esquema actualizado de %s a %s", current or "(sin versión)", head)


def new_revision(message: str) -> Path:
    """Genera una migración nueva comparando los modelos con el esquema actual (desarrollo).

    Usa una base de datos temporal migrada hasta la última revisión, así que no necesita
    ninguna base de datos real.
    """
    from rovlab.db.session import make_engine

    with tempfile.TemporaryDirectory() as tmp:
        engine = make_engine(f"sqlite:///{(Path(tmp) / 'migrar.db').as_posix()}")
        try:
            upgrade_to_head(engine)
            config = alembic_config()
            with engine.begin() as conn:
                config.attributes["connection"] = conn
                rev_id = f"{len(known_revisions()) + 1:04d}"  # numeración secuencial
                script = command.revision(config, message=message, autogenerate=True, rev_id=rev_id)
        finally:
            engine.dispose()
    assert script is not None and not isinstance(script, list)
    return Path(script.path)
