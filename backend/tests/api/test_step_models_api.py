"""STEP desde la web sin OpenCascade (incremento 11): subida, reglas, previsualización,
aplicación del resultado y borrado. Los trabajos en segundo plano se sustituyen por uno que
no lanza nada; el recorrido con el proceso de verdad está en integration/test_step_web.py.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from rovlab.api.main import create_app
from rovlab.api.step_jobs import Job, JobKind, ResultHandler, StepJobs
from rovlab.cad.model import CadComponent, CadModel, CadPart, model_to_dict
from rovlab.db.models import StepModel
from rovlab.importers.shapes_file import ShapeEntry, shapes_file_bytes
from rovlab.physics.surface import Shape

API = "/api/v1"
ADMIN = {"username": "admin", "password": "contraseña-larga"}
FAKE_STEP = b"ISO-10303-21;\nHEADER;\nENDSEC;\nEND-ISO-10303-21;\n"
L = 1e-3

MODEL = CadModel(
    source_name="ficticio.step",
    sha256="0" * 64,
    root_name="Ficticio",
    components=(
        CadComponent("Bateria", "Bateria", (CadPart("Bateria", 1.2 * L, (0.1, 0.0, 0.0)),)),
        CadComponent("Espuma", "Espuma", (CadPart("Espuma", 2.0 * L, (0.0, 0.0, 0.2)),)),
    ),
)
CSV = (
    "nombre;tipo;masa [kg];fuente_masa;volumen [L];fuente_volumen;cg_x [mm];cg_y [mm];"
    "cg_z [mm];fuente_posicion\n"
    "Bateria;estanco;2,5;medido;1,2;cad;100;0;0;cad\n"
    "Espuma;espuma;0,576;fabricante;2;cad;0;0;200;cad\n"
)


class NoJobs(StepJobs):
    """Guarda lo que se pide sin lanzar ningún proceso."""

    def submit(
        self, step_model_id: int, kind: JobKind, request: dict[str, Any], on_result: ResultHandler
    ) -> Job:
        job = Job(f"{kind}-{step_model_id}", step_model_id, kind, request, on_result)
        self._jobs[job.id] = job  # pyright: ignore[reportPrivateUsage]
        return job


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    app = create_app(data_dir=tmp_path, serve_frontend=False)
    app.state.step_jobs = NoJobs(tmp_path / "trabajos")
    c = TestClient(app)
    assert c.post(f"{API}/auth/setup", json=ADMIN).status_code == 201
    return c


def _step(client: TestClient) -> dict[str, Any]:
    rov = client.post(f"{API}/rovs", json={"code": "F1", "name": "Ficticio"}).json()
    r = client.post(
        f"{API}/rovs/{rov['id']}/step-models",
        files={"file": ("Ficticio.STEP", FAKE_STEP, "application/octet-stream")},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _set(client: TestClient, step_id: int, **values: Any) -> None:
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        row = db.get(StepModel, step_id)
        for k, v in values.items():
            setattr(row, k, v)
        db.commit()


def test_upload_rejects_what_is_not_a_step(client: TestClient) -> None:
    rov = client.post(f"{API}/rovs", json={"code": "F1", "name": "Ficticio"}).json()
    r = client.post(
        f"{API}/rovs/{rov['id']}/step-models",
        files={"file": ("foto.jpg", b"\xff\xd8\xff\xe0 no soy un STEP", "image/jpeg")},
    )
    assert r.status_code == 422
    assert "ISO-10303-21" in r.json()["detail"]
    root: Path = client.app.state.attachments.root  # type: ignore[attr-defined]
    assert not [p for p in root.rglob("*") if p.is_file()]


def test_rules_preview_and_settings(client: TestClient) -> None:
    step = _step(client)
    step_id = step["id"]
    assert step["filename"] == "Ficticio.STEP" and not step["analyzed"]
    assert step["job"]["kind"] == "analyze"
    # Sin leer, no se puede previsualizar.
    assert client.post(f"{API}/step-models/{step_id}/preview", json={}).status_code == 409

    _set(client, step_id, cad_model=model_to_dict(MODEL))
    template = client.get(f"{API}/step-models/{step_id}/rules-template").json()
    assert [r["patron"] for r in template if not r["patron"].startswith("#")] == [
        "Bateria",
        "Espuma",
    ]
    settings = {
        "rules": [
            {"patron": "Bateria", "tipo": "estanco", "masa": "2,5", "fuente_masa": "medido"},
            {"patron": "Espuma", "tipo": "espuma", "densidad": "288"},
        ],
        "axes": "x,y,z",
    }
    preview = client.post(f"{API}/step-models/{step_id}/preview", json=settings).json()
    assert preview["ok"] and preview["included"] == 2
    assert preview["mass_kg"] == pytest.approx(2.5 + 0.576)
    assert preview["volume_m3"] == pytest.approx(3.2 * L)

    saved = client.put(f"{API}/step-models/{step_id}/settings", json=settings).json()
    assert saved["settings"]["axes"] == "x,y,z"
    assert saved["settings"]["rules"][1]["densidad"] == "288"
    rules_csv = client.get(f"{API}/step-models/{step_id}/rules.csv")
    assert rules_csv.headers["content-disposition"].endswith("Ficticio_reglas.csv")
    assert "Espuma;espuma;;;288" in rules_csv.content.decode("utf-8-sig")

    # Generar con errores no lanza nada.
    bad = settings | {"axes": ""}
    r = client.post(f"{API}/step-models/{step_id}/generate", json=bad)
    assert r.status_code == 422 and "eje" in r.json()["detail"]


def test_parse_rules_file(client: TestClient) -> None:
    text = "patron;tipo;masa [g];fuente_masa\n# comentario\nMotor*;inundado;470;medido\n"
    r = client.post(
        f"{API}/step-rules/parse", files={"file": ("reglas.csv", text.encode(), "text/csv")}
    )
    out = r.json()
    assert out["issues"] == []
    assert out["rows"][0]["patron"] == "# comentario"
    assert out["rows"][1] | {} == {
        "patron": "Motor*",
        "tipo": "inundado",
        "volumen": "",
        "masa": "0,47",
        "densidad": "",
        "fuente_masa": "medido",
        "grupo": "",
        "notas": "",
    }


def test_apply_result_creates_a_configuration_with_shapes(client: TestClient) -> None:
    step = _step(client)
    step_id = step["id"]
    assert client.post(f"{API}/step-models/{step_id}/apply", json={}).status_code == 409

    store = client.app.state.attachments  # type: ignore[attr-defined]
    cube = Shape(np.zeros((1, 3)), np.array([1.2 * L]), 0.01)
    shapes = shapes_file_bytes([ShapeEntry("Bateria", cube)], {"step": "Ficticio.STEP"})
    _set(
        client,
        step_id,
        cad_model=model_to_dict(MODEL),
        result_csv_sha256=store.put_bytes(CSV.encode()).sha256,
        result_shapes_sha256=store.put_bytes(shapes).sha256,
        result_summary={"components": 2},
    )
    config = client.post(f"{API}/step-models/{step_id}/apply", json={}).json()
    assert config["name"] == "Ficticio"  # el nombre del fichero, sin la extensión
    by_name = {c["name"]: c for c in config["components"]}
    assert by_name["Bateria"]["shape_sha256"] and by_name["Espuma"]["shape_sha256"] is None

    # Una configuración congelada no se puede reemplazar.
    client.post(f"{API}/configurations/{config['id']}/freeze", json={"reason": "prueba"})
    r = client.post(f"{API}/step-models/{step_id}/apply", json={"configuration_id": config["id"]})
    assert r.status_code == 409

    # Borrar el STEP borra sus ficheros, salvo los que siguen en uso (la forma).
    files_before = {p.name for p in store.root.rglob("*") if p.is_file()}
    assert client.delete(f"{API}/step-models/{step_id}").status_code == 204
    files_after = {p.name for p in store.root.rglob("*") if p.is_file()}
    assert by_name["Bateria"]["shape_sha256"] in files_after
    assert len(files_after) == len(files_before) - 3  # el STEP, el CSV y el .rovformas
    assert client.get(f"{API}/rovs/{step['rov_id']}/step-models").json() == []
