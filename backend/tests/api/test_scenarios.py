from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from helpers import EXAMPLES_DIR
from rovlab.api.main import create_app

API = "/api/v1"
ADMIN = {"username": "admin", "password": "contraseña-larga"}
EXAMPLE = EXAMPLES_DIR / "rov_ficticio_popa.csv"  # +0,739 kg y proa arriba 11,3° (agua dulce)

SETTINGS: dict[str, Any] = {
    "points": [
        {"name": "proa abajo", "kind": "ballast", "position_m": [0.25, 0, -0.15],
         "max_amount": 1.5, "step": 0.05},
        {"name": "popa arriba", "kind": "foam", "position_m": [-0.25, 0, 0.15],
         "max_amount": 0.002, "step": 0.00025},
    ],
    "movables": [
        {"component_name": "Batería", "min_shift_m": [-0.02, 0, 0],
         "max_shift_m": [0.1, 0, 0], "step_m": 0.01},
    ],
    "objective": {"net_buoyancy_min_kg": 0.05, "net_buoyancy_max_kg": 0.3},
    "alternatives": 4,
}  # fmt: skip


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    c = TestClient(create_app(data_dir=tmp_path, serve_frontend=False))
    assert c.post(f"{API}/auth/setup", json=ADMIN).status_code == 201
    return c


def _rov_with_example(client: TestClient) -> tuple[int, int]:
    rov = client.post(f"{API}/rovs", json={"code": "F1", "name": "Ficticio"}).json()
    config = client.post(f"{API}/rovs/{rov['id']}/configurations", json={"name": "base"}).json()
    with EXAMPLE.open("rb") as fh:
        r = client.post(
            f"{API}/configurations/{config['id']}/import",
            files={"file": (EXAMPLE.name, fh, "text/csv")},
        )
    assert r.status_code == 200, r.text
    return rov["id"], config["id"]


def test_solver_settings_round_trip(client: TestClient) -> None:
    rov_id, _ = _rov_with_example(client)
    empty = client.get(f"{API}/rovs/{rov_id}/solver-settings").json()
    assert empty["points"] == [] and empty["objective"]["minimize"] == "combined"

    saved = client.put(f"{API}/rovs/{rov_id}/solver-settings", json=SETTINGS)
    assert saved.status_code == 200, saved.text
    again = client.get(f"{API}/rovs/{rov_id}/solver-settings").json()
    assert [p["name"] for p in again["points"]] == ["proa abajo", "popa arriba"]
    assert again["movables"][0]["component_name"] == "Batería"

    bad = {**SETTINGS, "points": [SETTINGS["points"][0], SETTINGS["points"][0]]}
    assert client.put(f"{API}/rovs/{rov_id}/solver-settings", json=bad).status_code == 422


def test_solve_then_create_scenario(client: TestClient) -> None:
    _, config_id = _rov_with_example(client)
    r = client.post(f"{API}/configurations/{config_id}/ballast-solve?rho=998.2", json=SETTINGS)
    assert r.status_code == 200, r.text
    data = r.json()
    assert not data["base_meets"] and data["base_violations"]
    assert data["base"]["attitude"]["bow_up_deg"] == pytest.approx(11.3, abs=0.05)
    best = data["alternatives"][0]
    assert best["meets"], best
    att = best["result"]["attitude"]
    assert abs(att["bow_up_deg"]) <= 1 and abs(att["heel_starboard_deg"]) <= 1
    assert 0.05 <= best["result"]["net_buoyancy_kg"] <= 0.3

    body = {
        "name": "propuesta 1",
        "additions": [{"point": a["point"], "amount": a["amount"]} for a in best["additions"]],
        "moves": [{"component_id": m["component_id"], "shift_m": m["shift_m"]}
                  for m in best["moves"]],
    }  # fmt: skip
    created = client.post(f"{API}/configurations/{config_id}/scenarios", json=body)
    assert created.status_code == 201, created.text
    scenario = created.json()
    assert scenario["parent_id"] == config_id and scenario["status"] == "draft"
    names = [c["name"] for c in scenario["components"]]
    for a in best["additions"]:
        prefix = "Lastre" if a["point"]["kind"] == "ballast" else "Espuma"
        assert f"{prefix} {a['point']['name']}" in names

    # El escenario da el mismo resultado que la alternativa; el origen no cambia
    result = client.get(f"{API}/configurations/{scenario['id']}/result?rho=998.2").json()
    assert result["net_buoyancy_kg"] == pytest.approx(best["result"]["net_buoyancy_kg"])
    assert result["input_hash"] == best["result"]["input_hash"]
    origin = client.get(f"{API}/configurations/{config_id}/result?rho=998.2").json()
    assert origin["attitude"]["bow_up_deg"] == pytest.approx(11.3, abs=0.05)

    events = client.get(f"{API}/configurations/{scenario['id']}/audit").json()
    assert any(e["action"] == "scenario" for e in events)


def test_scenario_validation(client: TestClient) -> None:
    _, config_id = _rov_with_example(client)
    url = f"{API}/configurations/{config_id}/scenarios"
    assert client.post(url, json={"name": "vacío"}).status_code == 422
    point = SETTINGS["points"][0]
    too_much = {"name": "x", "additions": [{"point": point, "amount": 9}]}
    assert client.post(url, json=too_much).status_code == 422
    foreign = {"name": "x", "moves": [{"component_id": 99999, "shift_m": [0.01, 0, 0]}]}
    assert client.post(url, json=foreign).status_code == 422


def test_solver_rejects_unknown_movable(client: TestClient) -> None:
    _, config_id = _rov_with_example(client)
    body = {**SETTINGS, "movables": [{**SETTINGS["movables"][0], "component_name": "Nada"}]}
    r = client.post(f"{API}/configurations/{config_id}/ballast-solve?rho=998.2", json=body)
    assert r.status_code == 422 and "Nada" in r.json()["detail"]


def test_compare_base_and_scenario(client: TestClient) -> None:
    _, config_id = _rov_with_example(client)
    configs = client.get(f"{API}/configurations/{config_id}").json()["components"]
    battery = next(c for c in configs if c["name"] == "Batería")
    body = {
        "name": "batería adelante",
        "moves": [{"component_id": battery["id"], "shift_m": [0.05, 0, 0]}],
        "additions": [{"point": SETTINGS["points"][0], "amount": 0.2}],
    }
    scenario = client.post(f"{API}/configurations/{config_id}/scenarios", json=body).json()

    r = client.get(
        f"{API}/configurations/compare",
        params={"ids": [config_id, scenario["id"]], "rho": 998.2},
    )
    assert r.status_code == 200, r.text
    data = r.json()
    a, b = data["configurations"]
    assert a["result"]["attitude"]["bow_up_deg"] > b["result"]["attitude"]["bow_up_deg"]
    by_key = {d["key"]: d for d in data["components"]}
    assert by_key["Batería"]["status"] == "changed"
    assert "cg_m" in by_key["Batería"]["changed_fields"]
    assert by_key["Lastre proa abajo"]["status"] == "added"
    assert by_key["Lastre proa abajo"]["components"][0] is None
    assert by_key["Cámara"]["status"] == "same"


def test_compare_validation(client: TestClient) -> None:
    _, config_id = _rov_with_example(client)
    url = f"{API}/configurations/compare"
    assert client.get(url, params={"ids": [config_id], "rho": 1000}).status_code == 422
    assert client.get(url, params={"ids": [config_id, config_id], "rho": 1000}).status_code == 422
    assert client.get(url, params={"ids": [config_id, 999], "rho": 1000}).status_code == 404


def test_viewer_can_solve_but_not_save(client: TestClient, tmp_path: Path) -> None:
    rov_id, config_id = _rov_with_example(client)
    user = {"username": "lector", "password": "otra-contraseña", "role": "viewer"}
    assert client.post(f"{API}/users", json=user).status_code == 201
    viewer = TestClient(client.app)
    viewer.post(f"{API}/auth/login", json={"username": "lector", "password": "otra-contraseña"})
    url = f"{API}/configurations/{config_id}/ballast-solve?rho=998.2"
    assert viewer.post(url, json=SETTINGS).status_code == 200
    assert viewer.put(f"{API}/rovs/{rov_id}/solver-settings", json=SETTINGS).status_code == 403
    body = {"name": "x", "additions": [{"point": SETTINGS["points"][0], "amount": 0.1}]}
    r = viewer.post(f"{API}/configurations/{config_id}/scenarios", json=body)
    assert r.status_code == 403


def test_scenario_with_pieces_moved_in_3d(client: TestClient) -> None:
    rov_id, config_id = _rov_with_example(client)
    config = client.get(f"{API}/configurations/{config_id}").json()
    battery = next(c for c in config["components"] if c["name"] == "Batería")
    body = {
        "name": "batería a proa",
        "origin": "3d",
        "moves": [{"component_id": battery["id"], "shift_m": [0.08, 0, 0]}],
    }
    created = client.post(f"{API}/configurations/{config_id}/scenarios", json=body)
    assert created.status_code == 201, created.text
    moved = next(c for c in created.json()["components"] if c["name"] == "Batería")
    assert moved["cg_m"] == pytest.approx([-0.07, 0, -0.12])
    assert moved["cb_m"] == pytest.approx([-0.07, 0, -0.11])  # el CB se mueve con el CG
    assert "Movido (+80, +0, +0) mm en el visor 3D." in moved["notes"]

    timeline = client.get(f"{API}/rovs/{rov_id}/timeline").json()
    assert any("creado moviendo piezas en el 3D" in str(e) for e in timeline), timeline
    bad = {**body, "origin": "a mano"}
    assert client.post(f"{API}/configurations/{config_id}/scenarios", json=bad).status_code == 422
