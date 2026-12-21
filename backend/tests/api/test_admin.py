from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from rovlab.api.main import BackupSettings, create_app, run_daily_backup
from rovlab.db.backup import DAILY, list_backups
from rovlab.db.migrate import head_revision
from rovlab.db.session import DB_FILENAME

API = "/api/v1"
ADMIN = {"username": "admin", "password": "contraseña-larga"}


def _admin(app) -> TestClient:  # type: ignore[no-untyped-def]
    c = TestClient(app)
    assert c.post(f"{API}/auth/setup", json=ADMIN).status_code == 201
    return c


def test_backups_require_admin_and_configuration(tmp_path: Path) -> None:
    app = create_app(data_dir=tmp_path, serve_frontend=False)
    admin = _admin(app)
    status = admin.get(f"{API}/admin/backups").json()
    assert status["automatic"] is False and status["schema_revision"] == head_revision()
    assert admin.post(f"{API}/admin/backups").status_code == 409

    body = {"username": "lector", "password": "otra-contraseña", "role": "viewer"}
    assert admin.post(f"{API}/users", json=body).status_code == 201
    viewer = TestClient(app)
    viewer.post(f"{API}/auth/login", json={"username": "lector", "password": "otra-contraseña"})
    assert viewer.get(f"{API}/admin/backups").status_code == 403
    assert TestClient(app).get(f"{API}/admin/backups").status_code == 401


def test_manual_backup_from_the_api(tmp_path: Path) -> None:
    settings = BackupSettings(tmp_path / "backups")
    app = create_app(data_dir=tmp_path, serve_frontend=False, backups=settings)
    admin = _admin(app)
    created = admin.post(f"{API}/admin/backups")
    assert created.status_code == 201, created.text
    assert created.json()["kind"] == "manual"
    listed = admin.get(f"{API}/admin/backups").json()
    assert listed["automatic"] is True
    assert [b["name"] for b in listed["backups"]] == [created.json()["name"]]


def test_daily_backup_runs_once_per_interval_and_mirrors(tmp_path: Path) -> None:
    settings = BackupSettings(tmp_path / "backups", mirror_dir=tmp_path / "nas")
    create_app(data_dir=tmp_path, serve_frontend=False, backups=settings)
    db_file = tmp_path / DB_FILENAME
    first = run_daily_backup(db_file, settings)
    assert first is not None and (tmp_path / "nas" / first.name).is_file()
    assert run_daily_backup(db_file, settings) is None  # ya hay una de hoy
    eager = BackupSettings(tmp_path / "backups", interval=timedelta(0))
    assert run_daily_backup(db_file, eager) is not None
    assert len([b for b in list_backups(tmp_path / "backups") if b.kind == DAILY]) == 2


def test_unreachable_mirror_does_not_break_the_local_backup(tmp_path: Path) -> None:
    blocker = tmp_path / "no-es-carpeta"
    blocker.write_text("x")
    settings = BackupSettings(tmp_path / "backups", mirror_dir=blocker / "sub")
    create_app(data_dir=tmp_path, serve_frontend=False, backups=settings)
    assert run_daily_backup(tmp_path / DB_FILENAME, settings) is not None
