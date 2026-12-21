"""Motor SQLite (modo WAL), creación del esquema y datos iniciales."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from rovlab.db.migrate import upgrade_to_head
from rovlab.db.models import EnvironmentPreset
from rovlab.physics import STANDARD_GRAVITY

DB_FILENAME = "rovlab.db"

DEFAULT_ENVIRONMENTS = (
    ("Agua dulce (20 °C)", 998.2, "Densidad a 20 °C"),
    ("Agua de mar", 1025.0, "Valor típico; depende de salinidad y temperatura"),
    ("Agua de mar Mediterráneo (≈ 38 PSU, 20 °C)", 1027.5, "Aproximado"),
)


def default_data_dir() -> Path:
    """`ROVLAB_DATA_DIR` o, si no está definida, `./rovlab-data`."""
    env = os.environ.get("ROVLAB_DATA_DIR")
    return Path(env) if env else Path.cwd() / "rovlab-data"


def make_engine(url: str) -> Engine:
    engine = create_engine(url, connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_conn: Any, _record: Any) -> None:  # pyright: ignore[reportUnusedFunction]
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        if ":memory:" not in url:
            cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()

    return engine


def engine_for_dir(data_dir: Path) -> Engine:
    data_dir.mkdir(parents=True, exist_ok=True)
    return make_engine(f"sqlite:///{(data_dir / DB_FILENAME).as_posix()}")


def init_db(engine: Engine, backup_dir: Path | None = None) -> sessionmaker[Session]:
    """Aplica las migraciones pendientes y crea los preajustes de agua si no hay ninguno.

    Con `backup_dir`, si hay que migrar una base de datos con datos, antes se copia ahí.
    Devuelve la fábrica de sesiones.
    """
    upgrade_to_head(engine, backup_dir)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory() as session:
        if session.scalar(select(EnvironmentPreset.id).limit(1)) is None:
            session.add_all(
                EnvironmentPreset(
                    name=name,
                    water_density_kg_m3=rho,
                    gravity_m_s2=STANDARD_GRAVITY,
                    notes=notes,
                )
                for name, rho, notes in DEFAULT_ENVIRONMENTS
            )
            session.commit()
    return factory
