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


# --- visor 3D (incremento 7) ------------------------------------------------------------------


def _glb(client: TestClient, config_id: int, query: str = "") -> dict[str, Any]:
    import gzip

    from rovlab.cad.gltf import read_glb

    r = client.get(f"{API}/configurations/{config_id}/model.glb{query}")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "model/gltf-binary"
    data = r.content
    if data[:2] == b"\x1f\x8b":  # por si el cliente no descomprime
        data = gzip.decompress(data)
    return read_glb(data)[0]


def test_model_glb_places_shapes_at_their_cb(client: TestClient) -> None:
    _, config_id = _rov(client)
    # Sin formas: un cubo semitransparente por componente instalado con volumen.
    doc = _glb(client, config_id)
    components = client.get(f"{API}/configurations/{config_id}").json()["components"]
    shown = [c for c in components if c["installed"] and c["volume_m3"] > 0]
    nodes = doc["nodes"][1:]
    assert [n["extras"]["component_id"] for n in nodes] == [c["id"] for c in shown]
    assert not any(n["extras"]["has_shape"] for n in nodes)
    assert all(m.get("alphaMode") == "BLEND" for m in doc["materials"])
    assert doc["scenes"][0]["extras"]["configuration_id"] == config_id

    assert _upload(client, config_id, _shapes_file(client, config_id)).status_code == 200
    doc = _glb(client, config_id, "?resolution_mm=10")
    assert all(n["extras"]["has_shape"] for n in doc["nodes"][1:])
    # La caja de cada forma queda centrada en el CB del componente.
    for node, comp in zip(doc["nodes"][1:], shown, strict=True):
        primitive = doc["meshes"][node["mesh"]]["primitives"][0]
        acc = doc["accessors"][primitive["attributes"]["POSITION"]]
        centre = [(lo + hi) / 2 for lo, hi in zip(acc["min"], acc["max"], strict=True)]
        cb = comp["cb_m"] or comp["cg_m"]
        assert centre == pytest.approx(cb, abs=0.006), comp["name"]
    r = client.get(f"{API}/configurations/{config_id}/model.glb?download=true")
    assert r.headers["content-disposition"].startswith("attachment;")
    assert "F1_base.glb" in r.headers["content-disposition"]
    too_fine = client.get(f"{API}/configurations/{config_id}/model.glb?resolution_mm=1")
    assert too_fine.status_code == 422


# --- malla del CAD en el visor (incremento 9) ---------------------------------------------------


def _cad_box_mesh(side: float, centre: tuple[float, float, float]) -> Any:
    """Caja cerrada como malla del CAD, con su centro en `centre` (marco del ROV)."""
    from rovlab.cad.mesh import cad_mesh

    corners = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], dtype=float)
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    tris = [corners[[q[0], q[1], q[2]]] for q in quads] + [
        corners[[q[0], q[2], q[3]]] for q in quads
    ]
    faces = [i for i in range(6)] * 2
    pts = (np.array(tris) - 0.5) * side + np.asarray(centre)
    return cad_mesh(pts, np.array(faces), grid_m=0.001)


def test_cad_meshes_are_imported_shown_and_kept(client: TestClient) -> None:
    _, config_id = _rov(client)
    components = client.get(f"{API}/configurations/{config_id}").json()["components"]
    shown = [c for c in components if c["installed"] and c["volume_m3"] > 0]
    entries = []
    for c in components:
        if c["volume_m3"] <= 0:
            continue
        side = max(c["volume_m3"], 1e-6) ** (1 / 3) + 0.01
        # La malla, en el CAD, 1 m más allá: el visor la lleva al CB igual que la forma.
        entries.append(ShapeEntry(c["name"], _cube(side), _cad_box_mesh(side, (1.0, 0.0, 0.0))))
    r = _upload(client, config_id, shapes_file_bytes(entries, {"step": "prueba.step"}))
    assert r.status_code == 200, r.text
    assert r.json()["meshes"] == len(entries)
    by_name = {e.name: e for e in entries}

    doc = _glb(client, config_id)
    nodes = doc["nodes"][1:]
    assert all(n["extras"]["has_mesh"] for n in nodes)
    for node, comp in zip(nodes, shown, strict=True):
        primitive = doc["meshes"][node["mesh"]]["primitives"][0]
        assert "NORMAL" in primitive["attributes"]
        acc = doc["accessors"][primitive["attributes"]["POSITION"]]
        centre = [(lo + hi) / 2 for lo, hi in zip(acc["min"], acc["max"], strict=True)]
        # El centroide de la forma (el cubo de celdas, centrado en 0) va al CB; la malla
        # conserva su posición relativa a la forma: 1 m a proa del CB.
        cb = comp["cb_m"] or comp["cg_m"]
        shape_centre = by_name[comp["name"]].shape.centroid_m
        expected = [cb[i] + (1.0 if i == 0 else 0.0) - shape_centre[i] for i in range(3)]
        assert centre == pytest.approx(expected, abs=1e-5), comp["name"]

    meshes = {
        c["name"]: c["mesh_sha256"]
        for c in client.get(f"{API}/configurations/{config_id}").json()["components"]
    }
    assert all(meshes[c["name"]] for c in shown)
    _import_csv(client, config_id)  # reemplaza los componentes: conservan la malla por nombre
    again = client.get(f"{API}/configurations/{config_id}").json()["components"]
    assert {c["name"]: c["mesh_sha256"] for c in again} == meshes
    child = client.post(f"{API}/configurations/{config_id}/derive", json={"name": "v2"}).json()
    assert {c["name"]: c["mesh_sha256"] for c in child["components"]} == meshes

    # Un fichero de formas sin mallas las quita (no corresponderían a las formas nuevas).
    assert _upload(client, child["id"], _shapes_file(client, child["id"])).status_code == 200
    child_now = client.get(f"{API}/configurations/{child['id']}").json()["components"]
    assert not any(c["mesh_sha256"] for c in child_now)
    assert client.delete(f"{API}/configurations/{config_id}/shapes").status_code == 204
    assert not any(
        c["mesh_sha256"]
        for c in client.get(f"{API}/configurations/{config_id}").json()["components"]
    )
