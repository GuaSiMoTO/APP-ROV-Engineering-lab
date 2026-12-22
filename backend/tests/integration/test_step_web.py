"""Importar un STEP desde la web (incremento 11): subirlo, leerlo en segundo plano, completar
las reglas, generar el CSV y las formas, y aplicarlos a una configuración.

Usa el STEP sintético de `step_sample` y el proceso aparte de verdad; se omite sin OCP.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

pytest.importorskip("OCP")

from rovlab.api.main import create_app
from rovlab.api.step_jobs import StepJobs
from step_sample import write_test_step

API = "/api/v1"
ADMIN = {"username": "admin", "password": "contraseña-larga"}
RULES = [
    {"patron": "# Reglas del ROV de prueba"},
    {"patron": "Carcasa", "tipo": "estanco", "volumen": "envolvente", "densidad": "1190"},
    {"patron": "Bateria", "tipo": "estanco", "masa": "2,5", "fuente_masa": "medido"},
    {"patron": "Motor", "tipo": "inundado", "masa": "0,47", "fuente_masa": "medido"},
    {"patron": "Espuma", "tipo": "espuma", "densidad": "288", "fuente_masa": "fabricante"},
    {"patron": "Bastidor", "tipo": "solido", "densidad": "1240"},
]


@pytest.fixture(scope="module")
def step_bytes(tmp_path_factory: pytest.TempPathFactory) -> bytes:
    path = tmp_path_factory.mktemp("step") / "TestRov.step"
    write_test_step(path)
    return path.read_bytes()


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    c = TestClient(create_app(data_dir=tmp_path, serve_frontend=False))
    assert c.post(f"{API}/auth/setup", json=ADMIN).status_code == 201
    return c


def _wait(client: TestClient, step_id: int) -> dict[str, Any]:
    jobs: StepJobs = client.app.state.step_jobs  # type: ignore[attr-defined]
    job = jobs.latest(step_id)
    assert job is not None
    assert jobs.wait(job, timeout=180), "el trabajo no ha terminado"
    out = client.get(f"{API}/step-models/{step_id}/job").json()
    assert out["state"] == "done", out
    return out


def _upload(client: TestClient, rov_id: int, data: bytes) -> dict[str, Any]:
    r = client.post(
        f"{API}/rovs/{rov_id}/step-models",
        files={"file": ("TestRov.step", data, "application/octet-stream")},
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_step_from_upload_to_configuration(client: TestClient, step_bytes: bytes) -> None:
    rov = client.post(f"{API}/rovs", json={"code": "T1", "name": "Prueba"}).json()
    uploaded = _upload(client, rov["id"], step_bytes)
    step_id = uploaded["id"]
    assert uploaded["analyzed"] is False and uploaded["job"]["kind"] == "analyze"
    _wait(client, step_id)

    step = client.get(f"{API}/step-models/{step_id}").json()
    assert step["analyzed"] and step["components"] == 6
    pod = next(c for c in step["cad_components"] if c["id"] == "Carcasa")
    assert {p["path"]: p["count"] for p in pod["parts"]} == {"Carcasa/Tubo": 1, "Carcasa/Tapa": 2}

    # Sin reglas: faltan todas, y «añadir las que faltan» propone una fila por componente.
    empty = {"rules": [], "axes": "z,x,y"}
    preview = client.post(f"{API}/step-models/{step_id}/preview", json=empty).json()
    assert not preview["ok"]
    assert all(c["errors"] for c in preview["components"])
    missing = client.post(f"{API}/step-models/{step_id}/missing-rules", json=empty).json()
    assert [r["patron"] for r in missing] == ["Carcasa", "Bateria", "Motor", "Espuma", "Bastidor"]

    settings = {"rules": RULES, "axes": "z,x,y", "origin_mm": [0, 0, 0]}
    preview = client.post(f"{API}/step-models/{step_id}/preview", json=settings).json()
    assert preview["ok"], preview["issues"]
    by_id = {c["id"]: c for c in preview["components"]}
    assert by_id["Carcasa"]["rule"] == {"row": 1, "pattern": "Carcasa"}
    assert by_id["Carcasa"]["volume_pending"]  # la envolvente se calcula al generar
    assert by_id["Motor #2"]["rule"]["row"] == 3
    assert by_id["Bateria"]["mass_kg"] == pytest.approx(2.5)

    job = client.post(f"{API}/step-models/{step_id}/generate", json=settings).json()
    assert job["kind"] == "generate"
    _wait(client, step_id)
    step = client.get(f"{API}/step-models/{step_id}").json()
    result = step["result"]
    assert step["result_current"] and result["errors"] == []
    assert result["components"] == 6 and result["has_shapes"] and result["shapes"] >= 4
    assert result["triangles"] > 0
    assert step["settings"]["rules"][0]["patron"] == "# Reglas del ROV de prueba"

    # Ya con la envolvente en la caché, la previsualización la usa.
    preview = client.post(f"{API}/step-models/{step_id}/preview", json=settings).json()
    assert preview["pending_envelopes"] == 0
    batt = next(c for c in preview["components"] if c["id"] == "Bateria")
    assert batt["volume_m3"] == 0.0  # dentro de la envolvente de la carcasa

    # Cambiar las reglas deja el resultado desfasado.
    changed = settings | {"rules": [*RULES, {"patron": "# otra nota"}]}
    client.put(f"{API}/step-models/{step_id}/settings", json=changed)
    assert not client.get(f"{API}/step-models/{step_id}").json()["result_current"]
    client.put(f"{API}/step-models/{step_id}/settings", json=settings)
    assert client.get(f"{API}/step-models/{step_id}").json()["result_current"]

    csv_text = client.get(f"{API}/step-models/{step_id}/result.csv").content.decode("utf-8-sig")
    assert "Bateria" in csv_text and "dentro de la envolvente de 'Carcasa'" in csv_text
    rules_csv = client.get(f"{API}/step-models/{step_id}/rules.csv").content.decode("utf-8-sig")
    assert rules_csv.splitlines()[2] == "Carcasa;estanco;envolvente;;1190;;;"

    config = client.post(f"{API}/step-models/{step_id}/apply", json={"name": "Desde el STEP"})
    assert config.status_code == 200, config.text
    c = config.json()
    assert c["name"] == "Desde el STEP" and len(c["components"]) == 6
    with_shape = [x for x in c["components"] if x["shape_sha256"]]
    assert with_shape and all(x["mesh_sha256"] for x in with_shape)
    r = client.get(f"{API}/configurations/{c['id']}/result", params={"environment_id": 1})
    assert r.status_code == 200
    total = sum(x["mass_kg"] for x in c["components"])
    assert r.json()["total_mass_kg"] == pytest.approx(total)

    # Reemplazar en un borrador conserva sus cargas externas.
    draft = client.post(f"{API}/rovs/{rov['id']}/configurations", json={"name": "borrador"}).json()
    r = client.post(
        f"{API}/configurations/{draft['id']}/loads",
        json={"name": "cable", "force_z_n": -1, "point_m": [0, 0, 0]},
    )
    assert r.status_code == 201, r.text
    applied = client.post(
        f"{API}/step-models/{step_id}/apply", json={"configuration_id": draft["id"]}
    ).json()
    assert len(applied["components"]) == 6 and len(applied["external_loads"]) == 1

    # Un STEP nuevo del mismo ROV hereda las reglas y los ejes, y no se vuelve a leer si es
    # el mismo fichero.
    second = _upload(client, rov["id"], step_bytes)
    assert second["analyzed"] and second["job"] is None
    assert second["settings"]["axes"] == "z,x,y"
    assert len(second["settings"]["rules"]) == len(RULES)

    timeline = client.get(f"{API}/rovs/{rov['id']}/timeline").json()
    titles = [t["title"] for t in timeline]
    assert any("STEP «TestRov.step» subido" in t for t in titles)
    assert any("importados del STEP" in t for t in titles)


def test_a_broken_step_reports_the_error(client: TestClient) -> None:
    rov = client.post(f"{API}/rovs", json={"code": "T2", "name": "Roto"}).json()
    step = _upload(client, rov["id"], b"ISO-10303-21;\nesto no es un STEP de verdad\n")
    jobs: StepJobs = client.app.state.step_jobs  # type: ignore[attr-defined]
    job = jobs.latest(step["id"])
    assert job is not None and jobs.wait(job, timeout=120)
    out = client.get(f"{API}/step-models/{step['id']}/job").json()
    assert out["state"] == "error" and out["error"]
    assert client.post(f"{API}/step-models/{step['id']}/preview", json={}).status_code == 409
