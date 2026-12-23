"""Comparar ROV (incremento 16): estado de cada ROV y lo que le falta."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from rovlab.api.main import create_app

API = "/api/v1"
ADMIN = {"username": "admin", "password": "contraseña-larga"}
CSV_10INCH = (
    Path(__file__).resolve().parents[3]
    / "data"
    / "10inchRov"
    / "10inchRov_componentes_provisional.csv"
)
FRESH = "environment_id=1"  # agua dulce, 998,2 kg/m³


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    c = TestClient(create_app(data_dir=tmp_path, serve_frontend=False))
    assert c.post(f"{API}/auth/setup", json=ADMIN).status_code == 201
    return c


def _rov(client: TestClient, code: str) -> tuple[int, int]:
    rov = client.post(f"{API}/rovs", json={"code": code, "name": f"ROV {code}"}).json()
    config = client.post(f"{API}/rovs/{rov['id']}/configurations", json={"name": "Base"}).json()
    return rov["id"], config["id"]


def _ten_inch(client: TestClient) -> tuple[int, int]:
    rov_id, config_id = _rov(client, "10inchRov")
    with CSV_10INCH.open("rb") as fh:
        r = client.post(
            f"{API}/configurations/{config_id}/import",
            files={"file": (CSV_10INCH.name, fh, "text/csv")},
        )
    assert r.status_code == 200, r.text
    return rov_id, config_id


def _balanced(client: TestClient, code: str) -> tuple[int, int]:
    """Espuma arriba y lastre abajo en el mismo eje: nivelado y con +0,296 kg en agua dulce."""
    rov_id, config_id = _rov(client, code)
    base = f"{API}/configurations/{config_id}/components"
    common = {"mass_source": "measured", "volume_source": "measured", "position_source": "measured"}
    foam = {"name": "Espuma", "mass_kg": 0.5, "displacement_type": "foam", "volume_m3": 0.002}
    lead = {"name": "Lastre", "mass_kg": 1.3, "displacement_type": "solid", "volume_m3": 0.0001}
    for c, z in ((foam, 0.05), (lead, -0.05)):
        r = client.post(base, json={**c, **common, "cg_m": [0.0, 0.0, z]})
        assert r.status_code == 201, r.text
    return rov_id, config_id


def _overview(client: TestClient, query: str = "") -> dict[str, Any]:
    r = client.get(f"{API}/rovs/overview?{FRESH}{query}")
    assert r.status_code == 200, r.text
    return r.json()


def _codes(issues: list[dict[str, Any]]) -> list[str]:
    return [i["code"] for i in issues]


def test_fleet_ranks_rovs_by_the_work_they_need(client: TestClient) -> None:
    ten_id, _ = _ten_inch(client)
    _balanced(client, "Nivelado")
    _rov(client, "Vacio")
    q = {"text": "¿Cuánto pesa el POD?", "rov_id": ten_id}
    assert client.post(f"{API}/questions", json=q).status_code == 201

    out = _overview(client)
    assert out["environment"]["water_density_kg_m3"] == 998.2
    assert [r["code"] for r in out["rows"]] == ["10inchRov", "Nivelado", "Vacio"]
    ten, level, empty = out["rows"]

    # El 10inchRov provisional: flota de más, popa caída y escora, y los datos no bastan.
    assert ten["status"] == "fix" and ten["meets_objective"] is False
    f = ten["figures"]
    assert f["net_buoyancy_kg"] == pytest.approx(0.581, abs=5e-4)
    assert f["attitude"]["bow_up_deg"] == pytest.approx(11.6, abs=0.05)
    assert f["attitude"]["heel_starboard_deg"] == pytest.approx(5.1, abs=0.05)
    assert f["buoyancy_inconclusive"] is True
    assert f["estimated_mass_fraction"] > 0.5
    assert _codes(ten["issues"]) == [
        "net_high",
        "pitch",
        "heel",
        "inconclusive",
        "estimated",
        "no_tests",
        "questions",
    ]
    assert ten["issues"][1]["text"].startswith("Popa caída 11,6°")
    assert ten["open_questions"] == 1 and ten["objective_from_solver"] is False

    # Nivelado y con datos medidos: solo falta compararlo con el ROV real.
    assert level["status"] == "measure" and level["meets_objective"] is True
    assert level["figures"]["net_buoyancy_kg"] == pytest.approx(0.2962, abs=5e-4)
    assert level["figures"]["attitude"]["bow_up_deg"] == pytest.approx(0.0, abs=1e-9)
    assert _codes(level["issues"]) == ["no_tests"]
    assert level["issues"][0]["action"] == "test"

    # Sin componentes.
    assert empty["status"] == "empty" and empty["figures"] is None
    assert empty["issues"][0]["action"] == "import"


def test_pick_a_configuration_and_the_solver_objective(client: TestClient) -> None:
    rov_id, base_id = _balanced(client, "N1")
    empty = client.post(f"{API}/rovs/{rov_id}/configurations", json={"name": "Vacía"}).json()

    # Por defecto, la última modificada con componentes (no la vacía, aunque sea más nueva).
    row = _overview(client)["rows"][0]
    assert row["configuration"]["id"] == base_id and row["picked"] is False
    assert {c["name"] for c in row["configurations"]} == {"Base", "Vacía"}
    row = _overview(client, f"&pick={empty['id']}")["rows"][0]
    assert row["configuration"]["id"] == empty["id"] and row["picked"] is True
    assert row["status"] == "empty"

    # Con el objetivo del solver del ROV (neta de 0 a 0,1 kg), +0,296 kg es flotar de más.
    settings = {"objective": {"net_buoyancy_min_kg": 0.0, "net_buoyancy_max_kg": 0.1}}
    assert client.put(f"{API}/rovs/{rov_id}/solver-settings", json=settings).status_code == 200
    row = _overview(client)["rows"][0]
    assert row["objective_from_solver"] is True and row["status"] == "fix"
    assert _codes(row["issues"]) == ["net_high", "no_tests"]
    assert "+0,296 kg" in row["issues"][0]["text"] and "+0,100 kg" in row["issues"][0]["text"]


def test_fleet_needs_the_water_and_a_session(client: TestClient) -> None:
    assert client.get(f"{API}/rovs/overview").status_code == 422
    assert TestClient(client.app).get(f"{API}/rovs/overview?{FRESH}").status_code == 401
