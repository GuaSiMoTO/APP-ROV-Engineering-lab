"""Medir en el taller: plan de medidas, vista previa y versión nueva (incremento 12)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from rovlab.api.main import create_app

API = "/api/v1"
ADMIN = {"username": "admin", "password": "contraseña-larga"}

ROWS = """nombre;tipo;masa [kg];fuente_masa;volumen [L];fuente_volumen;cg_x [mm];cg_y [mm];cg_z [mm];cb_x [mm];cb_y [mm];cb_z [mm];fuente_posicion
Delantera;solido;4,0;estimado;3,5;cad;150;0;-50;;;;cad
Trasera;solido;2,0;estimado;1,6;cad;-300;0;-60;;;;cad
Bateria;estanco;2,5;medido;1,2;cad;70;0;-100;;;;cad
Flotador;espuma;0,6;fabricante;2,2;cad;0;0;120;0;0;130;cad
"""  # noqa: E501


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    c = TestClient(create_app(data_dir=tmp_path, serve_frontend=False))
    assert c.post(f"{API}/auth/setup", json=ADMIN).status_code == 201
    return c


def _config(client: TestClient) -> dict[str, Any]:
    rov = client.post(f"{API}/rovs", json={"code": "T1", "name": "Taller"}).json()
    config = client.post(f"{API}/rovs/{rov['id']}/configurations", json={"name": "base"}).json()
    r = client.post(
        f"{API}/configurations/{config['id']}/import",
        files={"file": ("c.csv", ROWS.encode("utf-8"), "text/csv")},
    )
    assert r.status_code == 200, r.text
    data: dict[str, Any] = r.json()
    return data


def _by_name(config: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {c["name"]: c for c in config["components"]}


def test_measurement_plan(client: TestClient) -> None:
    config = _config(client)
    r = client.get(f"{API}/configurations/{config['id']}/measurement-plan?rho=998.2")
    assert r.status_code == 200, r.text
    plan = r.json()
    first = plan["steps"][0]
    assert first["name"] == "Delantera" and first["variable"] == "mass"
    assert first["component_id"] == _by_name(config)["Delantera"]["id"]
    assert first["source"] == "estimado" and first["value"] == pytest.approx(4.0)
    assert "Bateria" not in {s["name"] for s in plan["steps"]}
    assert plan["steps"][-1]["net_sigma_after_kg"] < 0.3 * plan["net_buoyancy_kg"]["sigma"]
    assert plan["estimated_mass_fraction"] == pytest.approx(6.0 / 9.1)
    assert client.get(f"{API}/configurations/{config['id']}/measurement-plan").status_code == 422


def test_preview_does_not_save_and_flags_suspicious_values(client: TestClient) -> None:
    config = _config(client)
    ids = _by_name(config)
    body = {
        "entries": [
            {"component_id": ids["Delantera"]["id"], "mass_kg": 4.2, "mass_sigma_kg": 0.001},
            {"component_id": ids["Trasera"]["id"], "mass_kg": 2000.0},  # gramos por kg
        ]
    }
    r = client.post(f"{API}/configurations/{config['id']}/workshop/preview?rho=998.2", json=body)
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["before"]["total_mass_kg"] == pytest.approx(9.1)
    assert p["after"]["total_mass_kg"] == pytest.approx(9.1 + 0.2 + 1998)
    assert p["after"]["estimated_mass_fraction"] == 0
    assert [c["suspicious"] for c in p["changes"]] == [False, True]
    assert p["changes"][0]["before_source"] == "estimado"

    ok = {"entries": body["entries"][:1]}
    r = client.post(f"{API}/configurations/{config['id']}/workshop/preview?rho=998.2", json=ok)
    after, before = r.json()["after"], r.json()["before"]
    assert after["net_buoyancy_kg"]["sigma"] < 0.6 * before["net_buoyancy_kg"]["sigma"]
    assert after["net_buoyancy_kg"]["nominal"] == pytest.approx(
        before["net_buoyancy_kg"]["nominal"] - 0.2
    )
    unchanged = client.get(f"{API}/configurations/{config['id']}").json()
    assert _by_name(unchanged)["Delantera"]["mass_kg"] == pytest.approx(4.0)


def test_apply_creates_a_derived_version_with_measured_data(client: TestClient) -> None:
    config = _config(client)
    ids = _by_name(config)
    body = {
        "name": "pesadas",
        "entries": [
            {"component_id": ids["Delantera"]["id"], "mass_kg": 4.326, "mass_sigma_kg": 0.001,
             "note": "báscula de taller"},
            {"component_id": ids["Flotador"]["id"], "volume_m3": 0.00231,
             "cg_m": [0.01, 0.0, 0.125], "position_sigma_m": 0.003},
        ],
    }  # fmt: skip
    r = client.post(f"{API}/configurations/{config['id']}/workshop", json=body)
    assert r.status_code == 201, r.text
    child = r.json()
    assert child["parent_id"] == config["id"] and child["status"] == "draft"
    c = _by_name(child)
    front = c["Delantera"]
    assert front["mass_kg"] == pytest.approx(4.326)
    assert front["mass_source"] == "measured" and front["mass_sigma_kg"] == pytest.approx(0.001)
    assert (
        "Medido en taller" in front["notes"]
        and "4,326 kg (antes 4,000 kg, estimado)" in (front["notes"])
    )
    assert "báscula de taller" in front["notes"]
    foam = c["Flotador"]
    assert foam["volume_m3"] == pytest.approx(0.00231) and foam["volume_source"] == "measured"
    assert foam["cg_m"] == pytest.approx([0.01, 0.0, 0.125])
    assert foam["cb_m"] == pytest.approx([0.01, 0.0, 0.135])  # el CB conserva su separación
    assert foam["position_source"] == "measured"
    assert c["Trasera"]["mass_source"] == "estimated"  # lo no medido, igual
    parent = client.get(f"{API}/configurations/{config['id']}").json()
    assert _by_name(parent)["Delantera"]["mass_kg"] == pytest.approx(4.0)

    timeline = client.get(f"{API}/rovs/{config['rov_id']}/timeline").json()
    assert any("2 medidas del taller" in str(e) for e in timeline), timeline


def test_workshop_errors(client: TestClient) -> None:
    config = _config(client)
    cid = config["components"][0]["id"]
    url = f"{API}/configurations/{config['id']}/workshop"
    assert client.post(url, json={"name": "x", "entries": []}).status_code == 422
    assert (
        client.post(url, json={"name": "x", "entries": [{"component_id": cid}]}).status_code == 422
    )
    twice = [{"component_id": cid, "mass_kg": 1}, {"component_id": cid, "mass_kg": 2}]
    assert client.post(url, json={"name": "x", "entries": twice}).status_code == 422
    other = [{"component_id": 99999, "mass_kg": 1}]
    assert client.post(url, json={"name": "x", "entries": other}).status_code == 422
