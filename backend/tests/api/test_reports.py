"""Informes reproducibles, adjuntos de ensayo y línea temporal (incremento 4)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from helpers import EXAMPLES_DIR
from rovlab.api import reports
from rovlab.api.main import BackupSettings, create_app, run_daily_backup
from rovlab.db.attachments import AttachmentStore, sync_attachments
from rovlab.db.session import DB_FILENAME

API = "/api/v1"
ADMIN = {"username": "admin", "password": "contraseña-larga"}
EXAMPLE = EXAMPLES_DIR / "rov_ficticio_popa.csv"
PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00"
    b"\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8\xff\xff?\x00\x05\xfe\x02\xfe\xa7\x35\x81\x84"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    c = TestClient(create_app(data_dir=tmp_path, serve_frontend=False))
    assert c.post(f"{API}/auth/setup", json=ADMIN).status_code == 201
    return c


def _rov(client: TestClient, code: str = "F1") -> tuple[int, int]:
    rov = client.post(f"{API}/rovs", json={"code": code, "name": "Ficticio"}).json()
    config = client.post(f"{API}/rovs/{rov['id']}/configurations", json={"name": "base"}).json()
    with EXAMPLE.open("rb") as fh:
        r = client.post(
            f"{API}/configurations/{config['id']}/import",
            files={"file": (EXAMPLE.name, fh, "text/csv")},
        )
    assert r.status_code == 200, r.text
    return rov["id"], config["id"]


def _config_report(client: TestClient, config_id: int, **extra: Any) -> dict[str, Any]:
    body = {"title": "Estado inicial", "rho": 1000.0, **extra}
    r = client.post(f"{API}/configurations/{config_id}/reports", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _session(client: TestClient, config_id: int) -> int:
    body = {"name": "Tanque", "performed_at": "2026-12-20T10:00:00Z", "water_density_kg_m3": 1000}
    r = client.post(f"{API}/configurations/{config_id}/test-sessions", json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _upload(client: TestClient, sid: int, data: bytes = PNG, name: str = "proa.png") -> Any:
    return client.post(
        f"{API}/test-sessions/{sid}/attachments",
        files={"file": (name, data, "image/png")},
        data={"caption": "Vista de proa"},
    )


# --- informes ---------------------------------------------------------------------------------


def test_configuration_report_freezes_and_reproduces(client: TestClient) -> None:
    _, config_id = _rov(client)
    report = _config_report(client, config_id, bg_min_mm=20)
    assert client.get(f"{API}/configurations/{config_id}").json()["status"] == "frozen"
    section = report["content"]["configuration"]
    model = client.get(f"{API}/configurations/{config_id}/result?rho=1000&bg_min_mm=20").json()
    assert section["result"]["net_buoyancy_kg"] == model["net_buoyancy_kg"]
    assert section["result"]["input_hash"] == model["input_hash"]
    assert section["uncertainty"]["samples"] == 10_000
    assert len(section["configuration"]["components"]) == 15
    assert report["content"]["hypotheses"]
    check = client.post(f"{API}/reports/{report['id']}/verify").json()
    assert check["identical"] is True
    assert check["content_intact"] is True
    assert check["difference_count"] == 0
    assert "sigue igual" in check["sources"][0]


def test_report_shows_the_same_after_the_data_changes(client: TestClient) -> None:
    rov_id, config_id = _rov(client)
    report = _config_report(client, config_id)
    # la siguiente versión cambia un componente; el informe sigue con sus datos
    child = client.post(f"{API}/configurations/{config_id}/derive", json={"name": "v2"}).json()
    first = child["components"][0]
    r = client.patch(
        f"{API}/configurations/{child['id']}/components/{first['id']}", json={"mass_kg": 9.0}
    )
    assert r.status_code == 200
    again = client.get(f"{API}/reports/{report['id']}").json()
    assert again["content"] == report["content"]
    assert client.post(f"{API}/reports/{report['id']}/verify").json()["identical"] is True
    listed = client.get(f"{API}/rovs/{rov_id}/reports").json()
    assert [x["id"] for x in listed] == [report["id"]]
    assert listed[0]["subject"] == "base"


def test_verify_detects_a_different_engine_and_tampering(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, config_id = _rov(client)
    report = _config_report(client, config_id)
    # «motor nuevo»: el Monte Carlo da otras muestras
    original = reports.propagate

    def other_engine(*args: Any, **kwargs: Any) -> Any:
        kwargs["seed"] = kwargs.get("seed", 0) + 1
        return original(*args, **kwargs)

    monkeypatch.setattr(reports, "propagate", other_engine)
    check = client.post(f"{API}/reports/{report['id']}/verify").json()
    assert check["identical"] is False
    assert check["content_intact"] is True
    assert any(d["path"].startswith("configuration.uncertainty") for d in check["differences"])
    monkeypatch.setattr(reports, "propagate", original)
    # alguien cambia un número guardado directamente en la base de datos
    with sqlite3.connect(tmp_path / DB_FILENAME) as conn:
        (text,) = conn.execute("SELECT content FROM report").fetchone()
        content = json.loads(text)
        content["configuration"]["result"]["net_buoyancy_kg"] += 0.5
        conn.execute("UPDATE report SET content = ?", (json.dumps(content),))
    check = client.post(f"{API}/reports/{report['id']}/verify").json()
    assert check["content_intact"] is False
    assert check["identical"] is False
    assert [d["path"] for d in check["differences"]] == ["configuration.result.net_buoyancy_kg"]


def test_comparison_report_freezes_all(client: TestClient) -> None:
    _, config_id = _rov(client)
    child = client.post(f"{API}/configurations/{config_id}/derive", json={"name": "v2"}).json()
    body = {"title": "Antes y después", "configuration_ids": [config_id, child["id"]], "rho": 1000}
    r = client.post(f"{API}/reports/comparison", json=body)
    assert r.status_code == 201, r.text
    content = r.json()["content"]["comparison"]
    assert [c["name"] for c in content["comparison"]["configurations"]] == ["base", "v2"]
    assert client.get(f"{API}/configurations/{child['id']}").json()["status"] == "frozen"
    assert client.post(f"{API}/reports/{r.json()['id']}/verify").json()["identical"] is True
    repeated = {**body, "configuration_ids": [config_id, config_id]}
    assert client.post(f"{API}/reports/comparison", json=repeated).status_code == 422


def test_empty_configuration_cannot_be_reported(client: TestClient) -> None:
    rov = client.post(f"{API}/rovs", json={"code": "V", "name": "Vacío"}).json()
    config = client.post(f"{API}/rovs/{rov['id']}/configurations", json={"name": "x"}).json()
    r = client.post(
        f"{API}/configurations/{config['id']}/reports", json={"title": "t", "rho": 1000}
    )
    assert r.status_code == 409


def test_test_session_report_keeps_its_photos(client: TestClient, tmp_path: Path) -> None:
    _, config_id = _rov(client)
    sid = _session(client, config_id)
    model = client.get(f"{API}/configurations/{config_id}/result?rho=1000").json()
    m = {"data": {"kind": "air_weight", "mass_kg": model["total_mass_kg"]}}
    assert client.post(f"{API}/test-sessions/{sid}/measurements", json=m).status_code == 201
    photo = _upload(client, sid).json()
    body = {"title": "Ensayo de tanque", "tol_net_kg": 0.3}
    r = client.post(f"{API}/test-sessions/{sid}/reports", json=body)
    assert r.status_code == 201, r.text
    report = r.json()
    section = report["content"]["test_session"]
    assert section["tolerance_net_buoyancy_kg"] == 0.3
    assert section["analysis"]["comparisons"][0]["quantity"] == "mass"
    assert section["session"]["attachments"][0]["sha256"] == photo["sha256"]
    # se borra la foto del ensayo: el informe la sigue mostrando
    assert client.delete(f"{API}/attachments/{photo['id']}").status_code == 204
    shown = client.get(f"{API}/reports/{report['id']}/files/{photo['sha256']}")
    assert shown.status_code == 200 and shown.content == PNG
    assert client.post(f"{API}/reports/{report['id']}/verify").json()["identical"] is True
    # al borrar el informe (solo admin, con confirmación) ya no queda quien use el fichero
    assert client.delete(f"{API}/reports/{report['id']}").status_code == 422
    assert client.delete(f"{API}/reports/{report['id']}?confirm=true").status_code == 204
    assert not AttachmentStore(tmp_path / "attachments").exists(photo["sha256"])


# --- adjuntos ---------------------------------------------------------------------------------


def test_attachments_are_stored_once_by_content(client: TestClient, tmp_path: Path) -> None:
    _, config_id = _rov(client)
    sid = _session(client, config_id)
    a = _upload(client, sid)
    assert a.status_code == 201, a.text
    b = _upload(client, sid, name="otra.png").json()
    assert a.json()["sha256"] == b["sha256"]
    files = [p for p in (tmp_path / "attachments").rglob("*") if p.is_file()]
    assert len(files) == 1
    got = client.get(f"{API}/attachments/{b['id']}/file")
    assert got.status_code == 200 and got.content == PNG
    assert got.headers["content-type"] == "image/png"
    assert "inline" in got.headers["content-disposition"]
    session = client.get(f"{API}/test-sessions/{sid}").json()
    assert [x["filename"] for x in session["attachments"]] == ["proa.png", "otra.png"]
    r = client.patch(f"{API}/attachments/{b['id']}", json={"caption": "Popa"})
    assert r.json()["caption"] == "Popa"
    # el fichero se borra cuando ya no lo usa nadie
    client.delete(f"{API}/attachments/{a.json()['id']}")
    assert len([p for p in (tmp_path / "attachments").rglob("*") if p.is_file()]) == 1
    client.delete(f"{API}/attachments/{b['id']}")
    assert not [p for p in (tmp_path / "attachments").rglob("*") if p.is_file()]


def test_deleting_the_session_removes_unused_files(client: TestClient, tmp_path: Path) -> None:
    _, config_id = _rov(client)
    sid = _session(client, config_id)
    _upload(client, sid)
    assert client.delete(f"{API}/test-sessions/{sid}").status_code == 204
    assert not [p for p in (tmp_path / "attachments").rglob("*") if p.is_file()]


def test_attachment_size_limit(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from rovlab.api import field_tests

    monkeypatch.setattr(field_tests, "MAX_ATTACHMENT_MB", 1)
    _, config_id = _rov(client)
    sid = _session(client, config_id)
    r = _upload(client, sid, data=b"x" * (1024 * 1024 + 1), name="grande.bin")
    assert r.status_code == 413


def test_viewer_sees_but_does_not_upload(client: TestClient) -> None:
    _, config_id = _rov(client)
    sid = _session(client, config_id)
    photo = _upload(client, sid).json()
    report = _config_report(client, config_id)
    user = {"username": "lector", "password": "otra-contraseña", "role": "viewer"}
    assert client.post(f"{API}/users", json=user).status_code == 201
    viewer = TestClient(client.app)
    viewer.post(f"{API}/auth/login", json={"username": "lector", "password": "otra-contraseña"})
    assert viewer.get(f"{API}/attachments/{photo['id']}/file").status_code == 200
    assert viewer.get(f"{API}/reports/{report['id']}").status_code == 200
    assert viewer.post(f"{API}/reports/{report['id']}/verify").status_code == 200
    assert _upload(viewer, sid).status_code == 403
    assert (
        viewer.post(
            f"{API}/configurations/{config_id}/reports", json={"title": "x", "rho": 1000}
        ).status_code
        == 403
    )
    assert viewer.delete(f"{API}/reports/{report['id']}?confirm=true").status_code == 403
    assert TestClient(client.app).get(f"{API}/attachments/{photo['id']}/file").status_code == 401


def test_backups_include_attachments(tmp_path: Path) -> None:
    settings = BackupSettings(tmp_path / "backups", mirror_dir=tmp_path / "nas")
    app = create_app(data_dir=tmp_path, serve_frontend=False, backups=settings)
    client = TestClient(app)
    client.post(f"{API}/auth/setup", json=ADMIN)
    _, config_id = _rov(client)
    sha = _upload(client, _session(client, config_id)).json()["sha256"]
    assert run_daily_backup(tmp_path / DB_FILENAME, settings) is not None
    assert AttachmentStore(tmp_path / "backups" / "attachments").exists(sha)
    assert AttachmentStore(tmp_path / "nas" / "attachments").exists(sha)
    # se pierde la carpeta de adjuntos: se recupera de la copia (lo hace `rovlab restaurar`)
    AttachmentStore(tmp_path / "attachments").delete(sha)
    assert sync_attachments(tmp_path / "backups" / "attachments", tmp_path / "attachments") == 1
    assert AttachmentStore(tmp_path / "attachments").exists(sha)


# --- línea temporal ---------------------------------------------------------------------------


def test_timeline_tells_the_story_of_the_rov(client: TestClient) -> None:
    rov_id, config_id = _rov(client)
    child = client.post(f"{API}/configurations/{config_id}/derive", json={"name": "v2"}).json()
    for c in child["components"][:3]:
        client.patch(
            f"{API}/configurations/{child['id']}/components/{c['id']}", json={"notes": "revisado"}
        )
    sid = _session(client, config_id)
    for _ in range(2):
        m = {"data": {"kind": "air_weight", "mass_kg": 20.0}}
        client.post(f"{API}/test-sessions/{sid}/measurements", json=m)
    photo = _upload(client, sid).json()
    client.patch(f"{API}/attachments/{photo['id']}", json={"caption": "Proa"})
    report = _config_report(client, child["id"])
    entries = client.get(f"{API}/rovs/{rov_id}/timeline").json()
    titles = [e["title"] for e in entries]
    assert titles[0] == "Informe «Estado inicial» generado"
    assert entries[0]["report_id"] == report["id"]
    assert "«v2» congelada (informe)" in titles
    assert "Ensayo «Tanque»: 2 mediciones añadidas, 1 adjunto añadido, 1 adjunto cambiado" in titles
    assert "Ensayo «Tanque» registrado sobre «base»" in titles
    assert "«base» congelada (ensayo)" in titles
    assert "«v2»: 3 componentes cambiados" in titles
    assert "«v2» creada a partir de «base»" in titles
    assert titles[-1] == "ROV dado de alta"
    edit = next(e for e in entries if e["title"] == "«v2»: 3 componentes cambiados")
    assert edit["count"] == 3 and edit["configuration_exists"] is True
