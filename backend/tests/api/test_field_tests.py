from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from helpers import EXAMPLES_DIR
from rovlab.api.main import create_app

API = "/api/v1"
ADMIN = {"username": "admin", "password": "contraseña-larga"}
EXAMPLE = EXAMPLES_DIR / "rov_ficticio_popa.csv"
RHO = 1000.0


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    c = TestClient(create_app(data_dir=tmp_path, serve_frontend=False))
    assert c.post(f"{API}/auth/setup", json=ADMIN).status_code == 201
    return c


def _rov(client: TestClient) -> tuple[int, int]:
    rov = client.post(f"{API}/rovs", json={"code": "F1", "name": "Ficticio"}).json()
    config = client.post(f"{API}/rovs/{rov['id']}/configurations", json={"name": "base"}).json()
    with EXAMPLE.open("rb") as fh:
        r = client.post(
            f"{API}/configurations/{config['id']}/import",
            files={"file": (EXAMPLE.name, fh, "text/csv")},
        )
    assert r.status_code == 200, r.text
    return rov["id"], config["id"]


def _session(client: TestClient, config_id: int, name: str = "Tanque 1") -> dict[str, Any]:
    body = {
        "name": name,
        "performed_at": "2026-12-20T10:00:00Z",
        "operator": "técnico",
        "water_density_kg_m3": RHO,
    }
    r = client.post(f"{API}/configurations/{config_id}/test-sessions", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _model(client: TestClient, config_id: int) -> dict[str, Any]:
    return client.get(f"{API}/configurations/{config_id}/result?rho={RHO}").json()


def _add(client: TestClient, session_id: int, data: dict[str, Any]) -> dict[str, Any]:
    r = client.post(f"{API}/test-sessions/{session_id}/measurements", json={"data": data})
    assert r.status_code == 201, r.text
    return r.json()


def _perfect(client: TestClient, session_id: int, model: dict[str, Any]) -> None:
    _add(client, session_id, {"kind": "air_weight", "mass_kg": model["total_mass_kg"]})
    _add(client, session_id, {"kind": "submerged", "reading_kg": -model["net_buoyancy_kg"]})
    att = model["attitude"]
    reading = {"pitch_deg": att["bow_up_deg"], "roll_deg": att["heel_starboard_deg"]}
    _add(client, session_id, {"kind": "attitude", "readings": [reading] * 3})


def test_session_freezes_the_configuration(client: TestClient) -> None:
    _, config_id = _rov(client)
    session = _session(client, config_id)
    assert session["configuration_id"] == config_id and session["content_hash"]
    config = client.get(f"{API}/configurations/{config_id}").json()
    assert config["status"] == "frozen"
    events = client.get(f"{API}/configurations/{config_id}/audit").json()
    assert any(e["action"] == "freeze" and e["diff"].get("reason") == "ensayo" for e in events)
    # Un segundo ensayo de la misma configuración también vale
    _session(client, config_id, "Tanque 2")


def test_perfect_measurements_match_the_model(client: TestClient) -> None:
    rov_id, config_id = _rov(client)
    session = _session(client, config_id)
    _perfect(client, session["id"], _model(client, config_id))
    a = client.get(f"{API}/test-sessions/{session['id']}/analysis").json()
    assert not any(c["significant"] for c in a["comparisons"])
    assert a["validation"]["within"] is True
    assert a["diagnosis"][0].startswith("El modelo coincide")
    volume = next(c for c in a["comparisons"] if c["quantity"] == "volume")
    assert volume["derived"] and volume["difference"] == pytest.approx(0, abs=1e-9)

    tests = client.get(f"{API}/rovs/{rov_id}/test-sessions").json()
    assert tests["sessions"][0]["within_tolerance"] is True
    assert not tests["validated"]  # hace falta otra configuración


def test_two_configurations_within_tolerance_validate_the_model(client: TestClient) -> None:
    rov_id, config_id = _rov(client)
    _perfect(client, _session(client, config_id)["id"], _model(client, config_id))
    child = client.post(f"{API}/configurations/{config_id}/derive", json={"name": "v2"}).json()
    _perfect(client, _session(client, child["id"])["id"], _model(client, child["id"]))
    tests = client.get(f"{API}/rovs/{rov_id}/test-sessions").json()
    assert tests["validated"] and tests["validated_configurations"] == 2


def test_discrepancy_is_located_and_corrected(client: TestClient) -> None:
    _, config_id = _rov(client)
    model = _model(client, config_id)
    session = _session(client, config_id)
    # El ROV real pesa 1,5 kg más y flota 1,5 kg menos que el modelo (0,4 kg no sería
    # significativo: con las fuentes del ejemplo, la masa del modelo ya tiene σ ≈ 0,3 kg)
    _add(client, session["id"], {"kind": "air_weight", "mass_kg": model["total_mass_kg"] + 1.5})
    _add(client, session["id"],
         {"kind": "submerged", "reading_kg": -(model["net_buoyancy_kg"] - 1.5)})  # fmt: skip
    a = client.get(f"{API}/test-sessions/{session['id']}/analysis").json()
    by_q = {c["quantity"]: c for c in a["comparisons"]}
    assert by_q["mass"]["significant"] and by_q["net_buoyancy"]["significant"]
    assert by_q["mass"]["difference"] == pytest.approx(1.5)
    assert a["validation"]["net_buoyancy_ok"] is False
    assert a["adjustments"] and a["adjustments"][0]["variable"] == "mass"
    assert a["mass_shift"]["total"] == pytest.approx(1.5, abs=0.05)
    assert any(line.startswith("Lo más probable") for line in a["diagnosis"])
    assert a["explained"]

    r = client.post(
        f"{API}/test-sessions/{session['id']}/corrected-configuration", json={"name": "corregida"}
    )
    assert r.status_code == 201, r.text
    corrected = r.json()
    assert corrected["status"] == "draft" and corrected["parent_id"] == config_id
    touched = [c for c in corrected["components"] if "Corregido por el ensayo" in c["notes"]]
    assert touched and all(c["mass_source"] == "estimated" for c in touched)
    new = _model(client, corrected["id"])
    assert new["total_mass_kg"] == pytest.approx(model["total_mass_kg"] + 1.5, abs=0.1)

    # Elegir una sola corrección
    first = a["adjustments"][0]
    one = {"name": "solo una", "adjustments": [
        {"component_id": first["component_id"], "variable": first["variable"]}]}  # fmt: skip
    r = client.post(f"{API}/test-sessions/{session['id']}/corrected-configuration", json=one)
    assert r.status_code == 201
    assert sum("Corregido" in c["notes"] for c in r.json()["components"]) == 1


def test_measurement_crud_and_validation(client: TestClient) -> None:
    _, config_id = _rov(client)
    sid = _session(client, config_id)["id"]
    url = f"{API}/test-sessions/{sid}/measurements"
    assert client.get(f"{API}/test-sessions/{sid}/analysis").status_code == 422  # sin datos

    one_support = {"kind": "supports", "supports": [{"reading_kg": 10, "x_m": 0}]}
    assert client.post(url, json={"data": one_support}).status_code == 422
    m = _add(client, sid, {"kind": "air_weight", "mass_kg": 26.0, "sigma_kg": 0.02})
    r = client.patch(f"{url}/{m['id']}", json={"data": {"kind": "air_weight", "mass_kg": 26.1}})
    assert r.status_code == 200 and r.json()["data"]["mass_kg"] == 26.1
    other_kind = {"data": {"kind": "submerged", "reading_kg": 0.1}}
    assert client.patch(f"{url}/{m['id']}", json=other_kind).status_code == 422
    # Inclinación con el signo al revés: error legible
    readings = [{"shift_m": -0.1, "pitch_deg": -1}, {"shift_m": 0.1, "pitch_deg": 1}]
    wrong = {"kind": "inclining", "mass_kg": 0.5, "position_m": [0, 0, 0], "readings": readings}
    _add(client, sid, wrong)
    r = client.get(f"{API}/test-sessions/{sid}/analysis")
    assert r.status_code == 422 and "signo" in r.json()["detail"]

    session = client.get(f"{API}/test-sessions/{sid}").json()
    assert [x["kind"] for x in session["measurements"]] == ["air_weight", "inclining"]
    assert client.delete(f"{url}/{session['measurements'][1]['id']}").status_code == 204
    assert (
        client.patch(f"{API}/test-sessions/{sid}", json={"location": "piscina"}).status_code == 200
    )
    assert client.delete(f"{API}/test-sessions/{sid}").status_code == 204
    assert client.get(f"{API}/test-sessions/{sid}").status_code == 404


def test_viewer_can_read_but_not_record(client: TestClient) -> None:
    _, config_id = _rov(client)
    sid = _session(client, config_id)["id"]
    user = {"username": "lector", "password": "otra-contraseña", "role": "viewer"}
    assert client.post(f"{API}/users", json=user).status_code == 201
    viewer = TestClient(client.app)
    viewer.post(f"{API}/auth/login", json={"username": "lector", "password": "otra-contraseña"})
    assert viewer.get(f"{API}/test-sessions/{sid}").status_code == 200
    data = {"data": {"kind": "air_weight", "mass_kg": 26.0}}
    assert viewer.post(f"{API}/test-sessions/{sid}/measurements", json=data).status_code == 403


def test_out_of_tolerance_but_within_model_uncertainty(client: TestClient) -> None:
    # 0,3 kg menos de flotabilidad: fuera de la tolerancia (0,2 kg), pero dentro de la
    # incertidumbre del modelo del ejemplo (σ ≈ 0,4 kg): no se puede localizar el error
    _, config_id = _rov(client)
    model = _model(client, config_id)
    sid = _session(client, config_id)["id"]
    _add(client, sid, {"kind": "submerged", "reading_kg": -(model["net_buoyancy_kg"] - 0.3)})
    a = client.get(f"{API}/test-sessions/{sid}/analysis").json()
    assert not any(c["significant"] for c in a["comparisons"])
    assert a["validation"]["within"] is False
    assert a["diagnosis"][0].startswith("Las diferencias superan la tolerancia, pero caben")
