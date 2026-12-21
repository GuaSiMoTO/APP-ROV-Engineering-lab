"""Migraciones (Alembic), copias de seguridad, restauración y bloqueo del servidor."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Engine, inspect, select

from rovlab.db.backup import (
    BEFORE_MIGRATION,
    BEFORE_RESTORE,
    DAILY,
    BackupError,
    ServerLock,
    backup_database,
    integrity_ok,
    list_backups,
    mirror,
    prune,
    restore_database,
)
from rovlab.db.migrate import alembic_config, current_revision, head_revision, known_revisions
from rovlab.db.models import Base, Rov, User
from rovlab.db.session import DB_FILENAME, engine_for_dir, init_db


@pytest.fixture
def engine(tmp_path: Path) -> Engine:  # type: ignore[misc]
    e = engine_for_dir(tmp_path)
    yield e  # type: ignore[misc]
    e.dispose()


def _add_rov(engine: Engine, code: str) -> None:
    with init_db(engine)() as s:
        s.add(Rov(code=code, name=code))
        s.commit()


def _rov_codes(db_file: Path) -> list[str]:
    with sqlite3.connect(db_file) as conn:
        return [r[0] for r in conn.execute("SELECT code FROM rov ORDER BY code")]


# --- migraciones ---------------------------------------------------------------------------


def test_migrations_build_exactly_the_model_schema(engine: Engine) -> None:
    init_db(engine)
    assert current_revision(engine) == head_revision()
    with engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diffs == []


def test_pre_alembic_database_is_adopted_without_losing_data(
    tmp_path: Path, engine: Engine
) -> None:
    # Base de datos de antes de Alembic: el esquema 0001 sin las tablas de usuarios ni la
    # tabla de versiones (así eran las creadas con create_all)
    config = alembic_config()
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0001")
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP TABLE alembic_version")
        conn.exec_driver_sql("DROP TABLE user_session")
        conn.exec_driver_sql("DROP TABLE user_account")
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO rov (code, name, rov_type, notes, frame_origin_description, "
            "created_at, updated_at) VALUES ('VIEJO', 'v', '', '', '', '2026-01-01', '2026-01-01')"
        )
    backups = tmp_path / "backups"
    factory = init_db(engine, backups)
    assert current_revision(engine) == head_revision()
    with factory() as s:
        assert s.scalar(select(Rov.code)) == "VIEJO"
        assert s.scalar(select(User.id)) is None  # la tabla nueva existe y está vacía
    assert "user_account" in inspect(engine).get_table_names()
    copies = list_backups(backups)
    assert [b.kind for b in copies] == [BEFORE_MIGRATION]
    assert _rov_codes(copies[0].path) == ["VIEJO"]


def test_no_backup_when_nothing_to_migrate(tmp_path: Path, engine: Engine) -> None:
    init_db(engine, tmp_path / "backups")  # base de datos nueva: no hay nada que copiar
    init_db(engine, tmp_path / "backups")  # ya está al día
    assert list_backups(tmp_path / "backups") == []


def test_database_from_a_newer_version_is_refused(engine: Engine) -> None:
    init_db(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("UPDATE alembic_version SET version_num = '9999'")
    with pytest.raises(RuntimeError, match="más nueva"):
        init_db(engine)


# --- copias ----------------------------------------------------------------------------------


def test_backup_is_a_consistent_standalone_copy(tmp_path: Path, engine: Engine) -> None:
    _add_rov(engine, "R1")
    copy = backup_database(tmp_path / DB_FILENAME, tmp_path / "backups", DAILY)
    assert copy.path.parent == tmp_path / "backups"
    assert integrity_ok(copy.path)
    assert _rov_codes(copy.path) == ["R1"]
    # Autocontenida: sin ficheros -wal ni -shm
    assert not copy.path.with_name(copy.path.name + "-wal").exists()
    assert [b.path for b in list_backups(tmp_path / "backups")] == [copy.path]


def test_backup_of_a_missing_database_fails(tmp_path: Path) -> None:
    with pytest.raises(BackupError):
        backup_database(tmp_path / "no-existe.db", tmp_path / "backups")


def _fake(dest: Path, when: datetime, kind: str = DAILY) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / f"rovlab_{when:%Y%m%d-%H%M%S}_{kind}.db"
    path.write_bytes(b"")
    return path


def test_retention_keeps_30_daily_and_one_per_month(tmp_path: Path) -> None:
    dest = tmp_path / "backups"
    start = datetime(2026, 12, 21, 3, 0, tzinfo=UTC)
    daily = [_fake(dest, start - timedelta(days=i)) for i in range(120)]
    manual = _fake(dest, start - timedelta(days=500), "manual")
    removed = prune(dest, keep_daily=30, keep_monthly=24)
    kept = {b.path for b in list_backups(dest)}
    assert set(daily[:30]) <= kept
    assert manual in kept  # las copias manuales no se tocan
    older = [b for b in list_backups(dest) if b.kind == DAILY and b.path not in daily[:30]]
    months = [f"{b.taken_at:%Y-%m}" for b in older]
    assert len(months) == len(set(months))  # una por mes
    assert len(removed) == 120 - 30 - len(older)
    # De cada mes se queda la más reciente de las que están fuera de la ventana diaria
    for b in older:
        same_month = [p for p in daily[30:] if p.name[7:13] == f"{b.taken_at:%Y%m}"]
        assert b.path == max(same_month)


def test_mirror_copies_to_another_folder(tmp_path: Path, engine: Engine) -> None:
    _add_rov(engine, "R1")
    copy = backup_database(tmp_path / DB_FILENAME, tmp_path / "backups")
    target = mirror(copy, tmp_path / "nas")
    assert target.read_bytes() == copy.path.read_bytes()


# --- restauración -----------------------------------------------------------------------------


def test_restore_brings_back_the_old_state_and_keeps_a_safety_copy(
    tmp_path: Path, engine: Engine
) -> None:
    db_file = tmp_path / DB_FILENAME
    _add_rov(engine, "R1")
    copy = backup_database(db_file, tmp_path / "backups")
    _add_rov(engine, "R2")
    engine.dispose()  # como con el servidor parado

    safety = restore_database(db_file, copy.path, tmp_path / "backups", known_revisions())
    assert _rov_codes(db_file) == ["R1"]
    assert safety is not None and safety.kind == BEFORE_RESTORE
    assert _rov_codes(safety.path) == ["R1", "R2"]
    # La aplicación arranca normalmente sobre la base de datos restaurada
    with init_db(engine_for_dir(tmp_path))() as s:
        assert [r.code for r in s.scalars(select(Rov))] == ["R1"]


def test_restore_refuses_damaged_or_newer_backups(tmp_path: Path, engine: Engine) -> None:
    db_file = tmp_path / DB_FILENAME
    _add_rov(engine, "R1")
    damaged = tmp_path / "dañada.db"
    damaged.write_bytes(b"esto no es sqlite" * 100)
    with pytest.raises(BackupError, match="dañada"):
        restore_database(db_file, damaged, tmp_path / "backups", known_revisions())

    newer = backup_database(db_file, tmp_path / "backups")
    with sqlite3.connect(newer.path) as conn:
        conn.execute("UPDATE alembic_version SET version_num = '9999'")
    with pytest.raises(BackupError, match="más nueva"):
        restore_database(db_file, newer.path, tmp_path / "backups", known_revisions())
    assert _rov_codes(db_file) == ["R1"]  # sin cambios


# --- bloqueo ---------------------------------------------------------------------------------


def test_server_lock_is_exclusive(tmp_path: Path) -> None:
    first = ServerLock(tmp_path)
    assert first.acquire()
    with ServerLock(tmp_path).held() as second:
        assert not second
    first.release()
    with ServerLock(tmp_path).held() as third:
        assert third
