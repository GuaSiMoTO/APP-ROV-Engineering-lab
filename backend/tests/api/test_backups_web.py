"""Copias de seguridad desde la web (incremento 15): descargar, subir y restaurar."""

from __future__ import annotations

import hashlib
import io
import sqlite3
import zipfile
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from fastapi.testclient import TestClient

from rovlab.api.main import BackupSettings, create_app
from rovlab.api.step_jobs import Job, JobKind, ResultHandler, StepJobs
from rovlab.db.backup import SQLITE_MAGIC
from rovlab.db.migrate import alembic_config, head_revision
from rovlab.db.session import make_engine

API = "/api/v1"
ADMIN = {"username": "admin", "password": "contraseña-larga"}
FAKE_STEP = b"ISO-10303-21;\nHEADER;\nENDSEC;\nEND-ISO-10303-21;\n"


class NoJobs(StepJobs):
    """Guarda lo que se pide sin lanzar ningún proceso (el trabajo queda «en cola»)."""

    def submit(
        self, step_model_id: int, kind: JobKind, request: dict[str, Any], on_result: ResultHandler
    ) -> Job:
        job = Job(f"{kind}-{step_model_id}", step_model_id, kind, request, on_result)
        self._jobs[job.id] = job  # pyright: ignore[reportPrivateUsage]
        return job


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    settings = BackupSettings(tmp_path / "copias")
    app = create_app(data_dir=tmp_path / "datos", serve_frontend=False, backups=settings)
    app.state.step_jobs = NoJobs(tmp_path / "trabajos")
    c = TestClient(app)
    assert c.post(f"{API}/auth/setup", json=ADMIN).status_code == 201
    return c


def _rov(client: TestClient, code: str) -> dict[str, Any]:
    r = client.post(f"{API}/rovs", json={"code": code, "name": f"ROV {code}"})
    assert r.status_code == 201, r.text
    return r.json()


def _codes(client: TestClient) -> set[str]:
    return {r["code"] for r in client.get(f"{API}/rovs").json()}


def _finish_jobs(client: TestClient) -> None:
    for job in client.app.state.step_jobs._jobs.values():  # type: ignore[attr-defined]
        job.state = "done"


def test_export_upload_and_restore_round_trip(client: TestClient, tmp_path: Path) -> None:
    rov = _rov(client, "A1")
    r = client.post(
        f"{API}/rovs/{rov['id']}/step-models",
        files={"file": ("A1.STEP", FAKE_STEP, "application/octet-stream")},
    )
    assert r.status_code == 201, r.text
    sha = hashlib.sha256(FAKE_STEP).hexdigest()  # los adjuntos se guardan por contenido

    # Todos los datos en un .zip: la base de datos, el STEP y el LEEME.
    r = client.get(f"{API}/admin/backups/export.zip")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        names = set(zf.namelist())
        assert {"rovlab.db", "LEEME.txt", f"attachments/{sha[:2]}/{sha}"} <= names
        assert zf.read(f"attachments/{sha[:2]}/{sha}") == FAKE_STEP
    exported = r.content

    _rov(client, "B2")  # después de la copia: al restaurar desaparece
    up = client.post(
        f"{API}/admin/backups/upload",
        files={"file": ("datos.zip", exported, "application/zip")},
    )
    assert up.status_code == 201, up.text
    uploaded = up.json()
    assert uploaded["backup"]["kind"] == "subida"
    assert uploaded["schema_revision"] == head_revision()
    assert uploaded["attachments_added"] == 1 and uploaded["attachments_missing"] == 0
    name = uploaded["backup"]["name"]
    assert name in [b["name"] for b in client.get(f"{API}/admin/backups").json()["backups"]]

    # Un adjunto perdido en los datos se recupera de las copias al restaurar.
    lost = tmp_path / "datos" / "attachments" / sha[:2] / sha
    lost.unlink()

    restore = f"{API}/admin/backups/{name}/restore"
    assert client.post(restore, json={"confirm": "otra"}).status_code == 422
    busy = client.post(restore, json={"confirm": name})
    assert busy.status_code == 409 and "STEP" in busy.json()["detail"]  # el STEP «en cola»
    _finish_jobs(client)

    r = client.post(restore, json={"confirm": name})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["restored"] == name and out["relogin"] is False
    assert out["safety"]["kind"] == "antes-de-restaurar"
    assert out["schema_from"] == out["schema_to"] == head_revision()
    assert out["attachments_recovered"] == 1 and out["attachments_missing"] == 0
    assert lost.read_bytes() == FAKE_STEP
    # La misma sesión sigue abierta (el administrador está en la copia) y B2 ya no existe.
    assert _codes(client) == {"A1"}

    # Deshacer: restaurar la copia «antes de restaurar» devuelve B2.
    safety = out["safety"]["name"]
    r = client.post(f"{API}/admin/backups/{safety}/restore", json={"confirm": safety})
    assert r.status_code == 200, r.text
    assert _codes(client) == {"A1", "B2"}


def test_download_a_backup_and_reject_bad_uploads(client: TestClient, tmp_path: Path) -> None:
    created = client.post(f"{API}/admin/backups").json()
    r = client.get(f"{API}/admin/backups/{created['name']}/download")
    assert r.status_code == 200 and r.content.startswith(SQLITE_MAGIC)
    assert client.get(f"{API}/admin/backups/rovlab.db/download").status_code == 404
    assert client.get(f"{API}/admin/backups/..%2Frovlab.db/download").status_code == 404

    def upload(name: str, data: bytes) -> Any:
        return client.post(f"{API}/admin/backups/upload", files={"file": (name, data)})

    assert upload("notas.txt", b"hola").status_code == 422
    empty_zip = io.BytesIO()
    with zipfile.ZipFile(empty_zip, "w") as zf:
        zf.writestr("otra.db", b"x")
    r = upload("x.zip", empty_zip.getvalue())
    assert r.status_code == 422 and "rovlab.db" in r.json()["detail"]

    newer = tmp_path / "nueva.db"
    with sqlite3.connect(newer) as conn:
        conn.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        conn.execute("INSERT INTO alembic_version VALUES ('9999')")
    r = upload("nueva.db", newer.read_bytes())
    assert r.status_code == 422 and "más nueva" in r.json()["detail"]
    # Nada de lo rechazado queda en la carpeta de copias.
    assert [b["kind"] for b in client.get(f"{API}/admin/backups").json()["backups"]] == ["manual"]


def test_restore_a_copy_of_an_older_version_migrates_it(client: TestClient, tmp_path: Path) -> None:
    old = tmp_path / "antigua.db"
    engine = make_engine(f"sqlite:///{old.as_posix()}")
    config = alembic_config()
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0008")  # antes de las preguntas para el técnico
    engine.dispose()

    up = client.post(
        f"{API}/admin/backups/upload", files={"file": ("antigua.db", old.read_bytes())}
    )
    assert up.status_code == 201, up.text
    assert up.json()["schema_revision"] == "0008"
    name = up.json()["backup"]["name"]
    r = client.post(f"{API}/admin/backups/{name}/restore", json={"confirm": name})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["schema_from"] == "0008" and out["schema_to"] == head_revision()
    # La copia no tiene usuarios: hay que volver a empezar (y la sesión ya no vale).
    assert out["relogin"] is True
    assert client.get(f"{API}/rovs").status_code == 401
    assert client.get(f"{API}/auth/status").json()["setup_required"] is True


def test_maintenance_answers_503_and_only_admins_restore(client: TestClient) -> None:
    body = {"username": "lector", "password": "otra-contraseña", "role": "editor"}
    assert client.post(f"{API}/users", json=body).status_code == 201
    editor = TestClient(client.app)
    editor.post(f"{API}/auth/login", json={"username": "lector", "password": "otra-contraseña"})
    name = client.post(f"{API}/admin/backups").json()["name"]
    assert (
        editor.post(f"{API}/admin/backups/{name}/restore", json={"confirm": name}).status_code
        == 403
    )
    assert editor.get(f"{API}/admin/backups/export.zip").status_code == 403

    client.app.state.maintenance = "Restaurando"  # type: ignore[attr-defined]
    try:
        r = editor.get(f"{API}/rovs")
        assert r.status_code == 503 and r.json()["detail"] == "Restaurando"
    finally:
        client.app.state.maintenance = None  # type: ignore[attr-defined]
    assert editor.get(f"{API}/rovs").status_code == 200
