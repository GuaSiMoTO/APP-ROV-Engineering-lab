"""Biblioteca y profundidad (incremento 6): curvas de compresión, cálculo a profundidad,
catálogo, materiales, copia desde otro ROV y densidad TEOS-10."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from helpers import EXAMPLES_DIR
from rovlab.db.session import DB_FILENAME

API = "/api/v1"
ADMIN = {"username": "admin", "password": "contraseña-larga"}
EXAMPLE = EXAMPLES_DIR / "rov_ficticio_popa.csv"
FOAM = "Espuma sintáctica superior"
CURVE = [[1000.0, 0.99], [3000.0, 0.96]]


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    c = TestClient(create_app_for(tmp_path))
    assert c.post(f"{API}/auth/setup", json=ADMIN).status_code == 201
    return c


def create_app_for(path: Path) -> Any:
    from rovlab.api.main import create_app

    return create_app(data_dir=path, serve_frontend=False)


def _rov(client: TestClient, code: str = "F1") -> tuple[int, dict[str, Any]]:
    rov = client.post(f"{API}/rovs", json={"code": code, "name": "Ficticio"}).json()
    config = client.post(f"{API}/rovs/{rov['id']}/configurations", json={"name": "base"}).json()
    with EXAMPLE.open("rb") as fh:
        r = client.post(
            f"{API}/configurations/{config['id']}/import",
            files={"file": (EXAMPLE.name, fh, "text/csv")},
        )
    assert r.status_code == 200, r.text
    return rov["id"], client.get(f"{API}/configurations/{config['id']}").json()


def _component(config: dict[str, Any], name: str) -> dict[str, Any]:
    return next(c for c in config["components"] if c["name"] == name)


def _with_curve(client: TestClient, config: dict[str, Any]) -> dict[str, Any]:
    foam = _component(config, FOAM)
    r = client.patch(
        f"{API}/configurations/{config['id']}/components/{foam['id']}", json={"compression": CURVE}
    )
    assert r.status_code == 200, r.text
    assert r.json()["compression"] == CURVE
    return r.json()


def test_result_at_depth_loses_the_compressed_volume(client: TestClient) -> None:
    _, config = _rov(client)
    foam = _with_curve(client, config)
    cid = config["id"]
    top = client.get(f"{API}/configurations/{cid}/result?rho=1025").json()
    deep = client.get(f"{API}/configurations/{cid}/result?rho=1025&depth_m=2000").json()
    assert deep["depth_m"] == 2000
    lost = top["net_buoyancy_kg"] - deep["net_buoyancy_kg"]
    assert lost == pytest.approx(1025 * foam["volume_m3"] * 0.025, rel=1e-9)
    assert deep["notices"][0]["code"] == "at_depth"
    far = client.get(f"{API}/configurations/{cid}/result?rho=1025&depth_m=4000").json()
    assert any(n["code"] == "compression_extrapolated" for n in far["notices"])
    # Monte Carlo, comparador y solver aceptan la profundidad
    u = client.get(f"{API}/configurations/{cid}/uncertainty?rho=1025&depth_m=2000&samples=200")
    assert u.status_code == 200
    assert u.json()["net_buoyancy_kg"]["nominal"] == pytest.approx(deep["net_buoyancy_kg"])
    # sin curva no cambia nada (y se dice)
    r = client.patch(
        f"{API}/configurations/{cid}/components/{foam['id']}", json={"compression": None}
    )
    assert r.json()["compression"] is None
    same = client.get(f"{API}/configurations/{cid}/result?rho=1025&depth_m=2000").json()
    assert same["net_buoyancy_kg"] == pytest.approx(top["net_buoyancy_kg"])
    assert any(n["code"] == "foam_without_curve" for n in same["notices"])


def test_invalid_curves_are_rejected(client: TestClient) -> None:
    _, config = _rov(client)
    foam = _component(config, FOAM)
    url = f"{API}/configurations/{config['id']}/components/{foam['id']}"
    for bad in ([[100, 0.9], [50, 0.8]], [[100, 0.2]], [[-5, 1.0]]):
        assert client.patch(url, json={"compression": bad}).status_code == 422


def test_curve_survives_csv_export_import_and_derive(client: TestClient) -> None:
    _, config = _rov(client)
    _with_curve(client, config)
    text = client.get(f"{API}/configurations/{config['id']}/export.csv").content.decode("utf-8-sig")
    assert "1000:0,99; 3000:0,96" in text
    other = client.post(
        f"{API}/rovs/{config['rov_id']}/configurations", json={"name": "desde csv"}
    ).json()
    r = client.post(
        f"{API}/configurations/{other['id']}/import",
        files={"file": ("x.csv", text.encode("utf-8"), "text/csv")},
    )
    assert r.status_code == 200, r.text
    imported = client.get(f"{API}/configurations/{other['id']}").json()
    assert _component(imported, FOAM)["compression"] == CURVE
    child = client.post(f"{API}/configurations/{config['id']}/derive", json={"name": "v2"}).json()
    assert _component(child, FOAM)["compression"] == CURVE
    diff = client.get(f"{API}/configurations/compare?ids={other['id']}&ids={child['id']}&rho=1025")
    assert diff.status_code == 200
    assert "compression" in diff.json()["compared_fields"]


def test_report_at_depth_and_old_reports_still_verify(client: TestClient, tmp_path: Path) -> None:
    _, config = _rov(client)
    _with_curve(client, config)
    body = {"title": "A 2000 m", "rho": 1025.0, "depth_m": 2000}
    report = client.post(f"{API}/configurations/{config['id']}/reports", json=body).json()
    section = report["content"]["configuration"]
    assert section["depth_m"] == 2000
    assert section["result"]["depth_m"] == 2000
    assert any("2000 m de profundidad" in h for h in report["content"]["hypotheses"])
    assert client.post(f"{API}/reports/{report['id']}/verify").json()["identical"] is True

    # un informe de antes del incremento 6 no tiene los campos nuevos: sigue siendo idéntico
    child = client.post(f"{API}/configurations/{config['id']}/derive", json={"name": "v2"}).json()
    foam = _component(child, FOAM)
    client.patch(
        f"{API}/configurations/{child['id']}/components/{foam['id']}", json={"compression": None}
    )
    old = client.post(
        f"{API}/configurations/{child['id']}/reports", json={"title": "Antiguo", "rho": 1025.0}
    ).json()

    def strip(node: Any) -> Any:
        if isinstance(node, dict):
            return {
                k: strip(v)
                for k, v in node.items()  # pyright: ignore[reportUnknownVariableType]
                if k not in ("depth_m", "compression", "shape_sha256", "surface_requested")
            }
        if isinstance(node, list):
            return [strip(v) for v in node]  # pyright: ignore[reportUnknownVariableType]
        return node

    with sqlite3.connect(tmp_path / DB_FILENAME) as conn:
        (text,) = conn.execute("SELECT content FROM report WHERE id = ?", (old["id"],)).fetchone()
        conn.execute(
            "UPDATE report SET content = ? WHERE id = ?",
            (json.dumps(strip(json.loads(text))), old["id"]),
        )
    check = client.post(f"{API}/reports/{old['id']}/verify").json()
    assert check["identical"] is True, check["differences"]


def test_materials_are_seeded_and_make_components(client: TestClient) -> None:
    materials = client.get(f"{API}/materials").json()
    assert len(materials) == 8
    r3318 = next(m for m in materials if "R-3318" in m["name"])
    assert r3318["density_kg_m3"] == 288
    assert r3318["displacement_type"] == "foam"
    # el taller añade la curva del fabricante
    edited = {**{k: r3318[k] for k in ("name", "density_kg_m3", "displacement_type")}}
    edited |= {"density_source": "manufacturer", "compression": CURVE, "notes": "hoja técnica"}
    r = client.put(f"{API}/materials/{r3318['id']}", json=edited)
    assert r.status_code == 200, r.text
    _, config = _rov(client)
    body = {
        "material_id": r3318["id"],
        "name": "Espuma nueva",
        "volume_m3": 0.002,
        "cg_m": [0.1, 0.0, 0.2],
    }
    r = client.post(f"{API}/configurations/{config['id']}/components/from-material", json=body)
    assert r.status_code == 201, r.text
    comp = r.json()
    assert comp["mass_kg"] == pytest.approx(0.576)
    assert comp["displacement_type"] == "foam"
    assert comp["compression"] == CURVE
    assert comp["mass_source"] == "manufacturer"
    # crear, renombrar repetido y borrar
    new = {"name": "Titanio", "density_kg_m3": 4430}
    created = client.post(f"{API}/materials", json=new)
    assert created.status_code == 201
    assert client.post(f"{API}/materials", json=new).status_code == 409
    assert client.delete(f"{API}/materials/{created.json()['id']}").status_code == 204


def test_catalog_round_trip_between_rovs(client: TestClient) -> None:
    _, config = _rov(client)
    hull = _component(config, "Carcasa electrónica")
    body = {"configuration_id": config["id"], "component_id": hull["id"], "name": 'Carcasa 4"'}
    r = client.post(f"{API}/catalog/from-component", json=body)
    assert r.status_code == 201, r.text
    item = r.json()
    if hull["cb_m"] is not None:
        expected = [b - g for b, g in zip(hull["cb_m"], hull["cg_m"], strict=True)]
        assert item["cb_offset_m"] == pytest.approx(expected)
    assert item["has_shape"] is False
    assert [x["id"] for x in client.get(f"{API}/catalog").json()] == [item["id"]]

    _, other = _rov(client, "F2")
    body = {"catalog_item_id": item["id"], "cg_m": [0.2, 0.0, -0.05], "quantity": 2}
    r = client.post(f"{API}/configurations/{other['id']}/components/from-catalog", json=body)
    assert r.status_code == 201, r.text
    comp = r.json()
    assert comp["name"] == 'Carcasa 4"'
    assert comp["quantity"] == 2
    assert comp["position_source"] == "estimated"
    if item["cb_offset_m"] is not None:
        assert comp["cb_m"] == pytest.approx(
            [g + o for g, o in zip(comp["cg_m"], item["cb_offset_m"], strict=True)]
        )
    edit = {k: v for k, v in item.items() if k not in ("id", "has_shape", "created_by")}
    edit = {k: v for k, v in edit.items() if k not in ("created_at", "updated_at")}
    r = client.put(f"{API}/catalog/{item['id']}", json={**edit, "mass_kg": 3.0})
    assert r.status_code == 200
    assert r.json()["mass_kg"] == 3.0
    assert client.delete(f"{API}/catalog/{item['id']}").status_code == 204


def test_copy_components_from_another_rov(client: TestClient) -> None:
    _, source = _rov(client)
    _with_curve(client, source)
    rov2 = client.post(f"{API}/rovs", json={"code": "F2", "name": "Otro"}).json()
    target = client.post(f"{API}/rovs/{rov2['id']}/configurations", json={"name": "base"}).json()
    ids = [_component(source, n)["id"] for n in (FOAM, "Batería")]
    body = {"source_configuration_id": source["id"], "component_ids": ids}
    r = client.post(f"{API}/configurations/{target['id']}/components/copy", json=body)
    assert r.status_code == 201, r.text
    copied = r.json()
    assert [c["name"] for c in copied] == ["Batería", FOAM]  # en el orden de origen
    assert copied[1]["compression"] == CURVE
    assert copied[1]["cg_m"] == _component(source, FOAM)["cg_m"]
    wrong = {"source_configuration_id": source["id"], "component_ids": [999_999]}
    r = client.post(f"{API}/configurations/{target['id']}/components/copy", json=wrong)
    assert r.status_code == 404
    timeline = client.get(f"{API}/rovs/{rov2['id']}/timeline").json()
    assert timeline


def test_frozen_and_viewer_cannot_add(client: TestClient) -> None:
    _, config = _rov(client)
    materials = client.get(f"{API}/materials").json()
    body = {"material_id": materials[0]["id"], "name": "x", "volume_m3": 0.001, "cg_m": [0, 0, 0]}
    client.post(f"{API}/configurations/{config['id']}/freeze", json={"reason": "prueba"})
    r = client.post(f"{API}/configurations/{config['id']}/components/from-material", json=body)
    assert r.status_code == 409
    viewer = {"username": "consulta", "password": "otra-larga-123", "role": "viewer"}
    assert client.post(f"{API}/users", json=viewer).status_code == 201
    client.post(f"{API}/auth/logout")
    assert client.post(f"{API}/auth/login", json=viewer | {"role": None}).status_code == 200
    assert client.get(f"{API}/catalog").status_code == 200
    new = {"name": "Titanio", "density_kg_m3": 4430}
    assert client.post(f"{API}/materials", json=new).status_code == 403


def test_water_density_and_working_depth(client: TestClient) -> None:
    r = client.get(f"{API}/water-density?salinity=35&temperature_c=15")
    assert r.status_code == 200
    assert r.json()["density_kg_m3"] == pytest.approx(1025.97, abs=0.05)
    assert r.json()["method"].startswith("TEOS-10")
    fresh = client.get(f"{API}/water-density?salinity=0&temperature_c=20").json()
    assert fresh["density_kg_m3"] == pytest.approx(998.2, abs=0.05)
    assert client.get(f"{API}/water-density?salinity=60&temperature_c=15").status_code == 422
    rov_id, _ = _rov(client)
    r = client.patch(f"{API}/rovs/{rov_id}", json={"working_depth_m": 300})
    assert r.json()["working_depth_m"] == 300
    r = client.patch(f"{API}/rovs/{rov_id}", json={"working_depth_m": None})
    assert r.json()["working_depth_m"] is None
