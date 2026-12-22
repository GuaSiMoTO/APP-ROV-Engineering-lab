"""Formas de los componentes y flotación en superficie por la API (incremento 5)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from helpers import EXAMPLES_DIR
from rovlab.api.main import create_app
from rovlab.importers.shapes_file import ShapeEntry, shapes_file_bytes
from rovlab.physics.surface import Shape

API = "/api/v1"
ADMIN = {"username": "admin", "password": "contraseña-larga"}
EXAMPLE = EXAMPLES_DIR / "rov_ficticio_popa.csv"


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    c = TestClient(create_app(data_dir=tmp_path, serve_frontend=False))
    assert c.post(f"{API}/auth/setup", json=ADMIN).status_code == 201
    return c


def _rov(client: TestClient) -> tuple[int, int]:
    rov = client.post(f"{API}/rovs", json={"code": "F1", "name": "Ficticio"}).json()
    config = client.post(f"{API}/rovs/{rov['id']}/configurations", json={"name": "base"}).json()
    _import_csv(client, config["id"])
    return rov["id"], config["id"]


def _import_csv(client: TestClient, config_id: int) -> None:
    with EXAMPLE.open("rb") as fh:
        r = client.post(
            f"{API}/configurations/{config_id}/import",
            files={"file": (EXAMPLE.name, fh, "text/csv")},
        )
    assert r.status_code == 200, r.text


def _cube(side: float, cell: float = 0.01) -> Shape:
    axis = np.arange(-side / 2 + cell / 2, side / 2, cell)
    grid = np.stack(np.meshgrid(axis, axis, axis, indexing="ij"), axis=-1).reshape(-1, 3)
    return Shape(grid, np.full(len(grid), cell**3), cell)


def _shapes_file(client: TestClient, config_id: int, extra: tuple[str, ...] = ()) -> bytes:
    components = client.get(f"{API}/configurations/{config_id}").json()["components"]
    entries = [
        ShapeEntry(c["name"], _cube(max(c["volume_m3"], 1e-6) ** (1 / 3) + 0.01))
        for c in components
        if c["volume_m3"] > 0
    ]
    entries += [ShapeEntry(name, _cube(0.05)) for name in extra]
    return shapes_file_bytes(entries, {"step": "prueba.step"})


def _upload(client: TestClient, config_id: int, data: bytes) -> Any:
    return client.post(
        f"{API}/configurations/{config_id}/shapes",
        files={"file": ("prueba.rovformas", data, "application/zip")},
    )


def test_shapes_import_and_surface(client: TestClient) -> None:
    _, config_id = _rov(client)
    assert client.get(f"{API}/configurations/{config_id}/surface?rho=1000").status_code == 422
    r = _upload(client, config_id, _shapes_file(client, config_id, extra=("No existe",)))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["unmatched"] == ["No existe"] and body["source"]["step"] == "prueba.step"
    components = client.get(f"{API}/configurations/{config_id}").json()["components"]
    with_volume = [c for c in components if c["volume_m3"] > 0]
    assert all(c["shape_sha256"] for c in with_volume)
    assert sorted(body["matched"]) == sorted(c["name"] for c in with_volume)

    s = client.get(f"{API}/configurations/{config_id}/surface?rho=1000").json()
    model = client.get(f"{API}/configurations/{config_id}/result?rho=1000").json()
    assert s["floats"] is True and s["stable"] is True
    assert s["reserve_buoyancy_kg"] == pytest.approx(model["net_buoyancy_kg"])
    assert s["shaped_volume_fraction"] == 1.0
    assert s["attitude"] is not None
    assert {c["component_id"] for c in s["components"]} <= {c["id"] for c in components}
    assert s["profile"]["rows"] and s["stern"]["rows"]
    # Flota con parte del volumen fuera: el empuje sumergido iguala el peso.
    assert s["submerged_volume_m3"] * 1000 == pytest.approx(model["total_mass_kg"], rel=1e-9)


def test_shapes_survive_derive_and_reimport_and_are_removed(client: TestClient) -> None:
    _, config_id = _rov(client)
    assert _upload(client, config_id, _shapes_file(client, config_id)).status_code == 200
    before = {
        c["name"]: c["shape_sha256"]
        for c in client.get(f"{API}/configurations/{config_id}").json()["components"]
    }
    _import_csv(client, config_id)  # reemplaza los componentes: conservan la forma por nombre
    after = {
        c["name"]: c["shape_sha256"]
        for c in client.get(f"{API}/configurations/{config_id}").json()["components"]
    }
    assert after == before
    child = client.post(f"{API}/configurations/{config_id}/derive", json={"name": "v2"}).json()
    assert {c["name"]: c["shape_sha256"] for c in child["components"]} == before
    assert client.delete(f"{API}/configurations/{child['id']}/shapes").status_code == 204
    child_now = client.get(f"{API}/configurations/{child['id']}").json()
    assert not any(c["shape_sha256"] for c in child_now["components"])
    titles = [e["title"] for e in client.get(f"{API}/rovs/1/timeline").json()]
    assert any("formas de" in t and "importadas" in t for t in titles)
    assert any(t.endswith("formas quitadas") for t in titles)


def test_bad_or_foreign_shape_files_are_rejected(client: TestClient) -> None:
    _, config_id = _rov(client)
    assert _upload(client, config_id, b"no es un zip").status_code == 422
    foreign = shapes_file_bytes([ShapeEntry("Otra pieza", _cube(0.05))], {})
    r = _upload(client, config_id, foreign)
    assert r.status_code == 422 and "Ninguna forma" in r.json()["detail"]


def test_frozen_configuration_and_viewer_cannot_import(client: TestClient) -> None:
    _, config_id = _rov(client)
    data = _shapes_file(client, config_id)
    client.post(f"{API}/configurations/{config_id}/freeze", json={"reason": "prueba"})
    assert _upload(client, config_id, data).status_code == 409
    user = {"username": "lector", "password": "otra-contraseña", "role": "viewer"}
    assert client.post(f"{API}/users", json=user).status_code == 201
    viewer = TestClient(client.app)
    viewer.post(f"{API}/auth/login", json={"username": "lector", "password": "otra-contraseña"})
    assert _upload(viewer, config_id, data).status_code == 403


def test_configuration_report_includes_surface_and_reproduces(client: TestClient) -> None:
    _, config_id = _rov(client)
    assert _upload(client, config_id, _shapes_file(client, config_id)).status_code == 200
    r = client.post(f"{API}/configurations/{config_id}/reports", json={"title": "Sup", "rho": 1000})
    assert r.status_code == 201, r.text
    report = r.json()
    section = report["content"]["configuration"]
    assert section["surface_requested"] and section["surface"]["floats"]
    assert any("superficie" in h for h in report["content"]["hypotheses"])
    v = client.post(f"{API}/reports/{report['id']}/verify").json()
    assert v["identical"] and v["content_intact"], v
