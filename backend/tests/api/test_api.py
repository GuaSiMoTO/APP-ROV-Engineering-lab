from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from helpers import EXAMPLES_DIR
from rovlab.api.main import create_app
from rovlab.importers.csv_import import import_csv
from rovlab.physics import Environment, compute

EXAMPLE = EXAMPLES_DIR / "rov_ficticio_popa.csv"


ADMIN = {"username": "admin", "password": "contraseña-larga"}


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    """Cliente con un administrador ya creado y la sesión iniciada."""
    c = TestClient(create_app(data_dir=tmp_path, serve_frontend=False))
    assert c.post("/api/v1/auth/setup", json=ADMIN).status_code == 201
    return c


def _config(client: TestClient, code: str = "R1") -> dict[str, Any]:
    rov = client.post("/api/v1/rovs", json={"code": code, "name": "ROV de prueba"})
    assert rov.status_code == 201, rov.text
    config = client.post(f"/api/v1/rovs/{rov.json()['id']}/configurations", json={"name": "base"})
    assert config.status_code == 201, config.text
    return config.json()


def _import_example(client: TestClient, config_id: int) -> dict[str, Any]:
    with EXAMPLE.open("rb") as fh:
        response = client.post(
            f"/api/v1/configurations/{config_id}/import",
            files={"file": (EXAMPLE.name, fh, "text/csv")},
        )
    assert response.status_code == 200, response.text
    return response.json()


COMPONENT = {
    "name": "Espuma",
    "mass_kg": 0.5,
    "mass_source": "measured",
    "displacement_type": "foam",
    "volume_m3": 0.002,
    "volume_source": "manufacturer",
    "cg_m": [0.1, 0.0, 0.2],
}


def test_health_and_environment_presets(client: TestClient) -> None:
    assert client.get("/api/v1/health").json()["status"] == "ok"
    envs = client.get("/api/v1/environments").json()
    assert [e["water_density_kg_m3"] for e in envs][:2] == [998.2, 1025.0]


def test_imported_csv_gives_the_same_result_as_the_engine(client: TestClient) -> None:
    config = _config(client)
    imported = _import_example(client, config["id"])
    assert imported["component_count"] == len(imported["components"]) > 0

    result = client.get(f"/api/v1/configurations/{config['id']}/result", params={"rho": 998.2})
    assert result.status_code == 200, result.text
    data = result.json()

    parsed = import_csv(EXAMPLE)
    assert parsed.config is not None
    expected = compute(parsed.config, Environment(998.2))
    assert data["net_buoyancy_kg"] == pytest.approx(expected.net_buoyancy_kg)
    assert data["attitude"]["bow_up_deg"] == pytest.approx(expected.attitude.bow_up_deg)  # type: ignore[union-attr]
    assert data["input_hash"] == expected.input_hash
    # Cada contribución apunta a su componente
    ids = {c["id"] for c in imported["components"] if c["installed"]}
    assert {c["component_id"] for c in data["contributions"] if c["load_id"] is None} == ids


def test_export_roundtrip_keeps_the_content(client: TestClient, tmp_path: Path) -> None:
    config = _config(client)
    imported = _import_example(client, config["id"])
    exported = client.get(f"/api/v1/configurations/{config['id']}/export.csv")
    assert exported.status_code == 200
    assert exported.headers["content-type"].startswith("text/csv")

    other = _config(client, "R2")
    response = client.post(
        f"/api/v1/configurations/{other['id']}/import",
        files={"file": ("x.csv", exported.content, "text/csv")},
    )
    assert response.status_code == 200, response.text
    assert response.json()["content_hash"] == imported["content_hash"]
    assert [c["notes"] for c in response.json()["components"]] == [
        c["notes"] for c in imported["components"]
    ]


def test_preview_does_not_change_the_configuration(client: TestClient) -> None:
    config = _config(client)
    with EXAMPLE.open("rb") as fh:
        preview = client.post(
            f"/api/v1/configurations/{config['id']}/import/preview",
            files={"file": (EXAMPLE.name, fh, "text/csv")},
            params={"rho": 1000},
        )
    assert preview.status_code == 200
    body = preview.json()
    assert body["ok"] and body["components"] and body["result"] is not None
    assert client.get(f"/api/v1/configurations/{config['id']}").json()["components"] == []


def test_preview_reports_errors(client: TestClient) -> None:
    config = _config(client)
    bad = (
        "nombre;tipo;masa [kg];fuente_masa;volumen [L];fuente_volumen;"
        "cg_x [mm];cg_y [mm];cg_z [mm]\n"
        "A;flotador;1;medido;1;medido;0;0;0\n"
    )
    preview = client.post(
        f"/api/v1/configurations/{config['id']}/import/preview",
        files={"file": ("bad.csv", bad.encode(), "text/csv")},
    )
    body = preview.json()
    assert not body["ok"]
    assert any("tipo" in i["message"] and i["line"] == 2 for i in body["issues"])


def test_component_crud_and_audit(client: TestClient) -> None:
    config = _config(client)
    base = f"/api/v1/configurations/{config['id']}"
    created = client.post(f"{base}/components", json=COMPONENT)
    assert created.status_code == 201, created.text
    cid = created.json()["id"]
    assert created.json()["cb_m"] is None

    patched = client.patch(
        f"{base}/components/{cid}", json={"mass_kg": 0.6, "cb_m": [0.1, 0.0, 0.25]}
    )
    assert patched.status_code == 200
    assert patched.json()["mass_kg"] == 0.6
    assert patched.json()["cb_m"] == [0.1, 0.0, 0.25]

    reset = client.patch(f"{base}/components/{cid}", json={"cb_m": None})
    assert reset.json()["cb_m"] is None

    result = client.get(f"{base}/result", params={"rho": 1000}).json()
    assert result["net_buoyancy_kg"] == pytest.approx(2.0 - 0.6)

    assert client.delete(f"{base}/components/{cid}").status_code == 204
    actions = [e["action"] for e in client.get(f"{base}/audit").json()]
    assert actions == ["delete", "update", "update", "create", "create"]
    update = next(e for e in client.get(f"{base}/audit").json() if e["action"] == "update")
    assert update["diff"] == {"_subject": "Espuma", "cb_m": [[0.1, 0.0, 0.25], None]}


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ({"mass_kg": -1}, 422),
        ({"quantity": 0}, 422),
        ({"mass_source": "adivinado"}, 422),
        ({"name": None}, 422),
        ({"cg_m": [0, 0]}, 422),
    ],
)
def test_invalid_component_values(client: TestClient, change: dict[str, Any], status: int) -> None:
    config = _config(client)
    base = f"/api/v1/configurations/{config['id']}/components"
    cid = client.post(base, json=COMPONENT).json()["id"]
    assert client.patch(f"{base}/{cid}", json=change).status_code == status


def test_uninstalled_components_do_not_count(client: TestClient) -> None:
    config = _config(client)
    base = f"/api/v1/configurations/{config['id']}"
    client.post(f"{base}/components", json=COMPONENT)
    client.post(f"{base}/components", json={**COMPONENT, "name": "Lastre", "installed": False})
    result = client.get(f"{base}/result", params={"rho": 1000}).json()
    assert len(result["contributions"]) == 1
    assert result["total_mass_kg"] == pytest.approx(0.5)


def test_result_needs_water_and_components(client: TestClient) -> None:
    config = _config(client)
    base = f"/api/v1/configurations/{config['id']}"
    assert client.get(f"{base}/result").status_code == 422
    client.post(f"{base}/components", json=COMPONENT)
    assert client.get(f"{base}/result").status_code == 422
    env_id = client.get("/api/v1/environments").json()[1]["id"]
    result = client.get(f"{base}/result", params={"environment_id": env_id}).json()
    assert result["environment"]["water_density_kg_m3"] == 1025.0


def test_freeze_blocks_edits_and_derive_copies(client: TestClient) -> None:
    config = _config(client)
    base = f"/api/v1/configurations/{config['id']}"
    assert client.post(f"{base}/freeze").status_code == 409  # vacía
    _import_example(client, config["id"])
    frozen = client.post(f"{base}/freeze")
    assert frozen.status_code == 200
    assert frozen.json()["status"] == "frozen"

    assert client.post(f"{base}/components", json=COMPONENT).status_code == 409
    first = frozen.json()["components"][0]["id"]
    assert client.patch(f"{base}/components/{first}", json={"mass_kg": 1}).status_code == 409
    assert client.patch(base, json={"notes": "ensayo del lunes"}).status_code == 200
    assert client.patch(base, json={"name": "otro"}).status_code == 409
    assert client.delete(base).status_code == 409

    child = client.post(f"{base}/derive", json={"name": "con más espuma"})
    assert child.status_code == 201
    body = child.json()
    assert body["status"] == "draft" and body["parent_id"] == config["id"]
    assert body["content_hash"] == frozen.json()["content_hash"]
    new_base = f"/api/v1/configurations/{body['id']}"
    assert client.post(f"{new_base}/components", json=COMPONENT).status_code == 201


def test_duplicate_codes_are_rejected(client: TestClient) -> None:
    _config(client, "R1")
    response = client.post("/api/v1/rovs", json={"code": "R1", "name": "otro"})
    assert response.status_code == 409


def test_rov_listing_includes_configurations(client: TestClient) -> None:
    config = _config(client)
    _import_example(client, config["id"])
    rovs = client.get("/api/v1/rovs").json()
    assert rovs[0]["configurations"][0]["component_count"] > 0


def test_spa_is_served_with_fallback(tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>rovlab</html>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    client = TestClient(create_app(data_dir=tmp_path / "data", frontend_dir=dist))
    assert "rovlab" in client.get("/").text
    assert "rovlab" in client.get("/rovs/3").text  # rutas del cliente
    assert client.get("/assets/app.js").text == "console.log(1)"
    assert client.get("/api/v1/no-existe").status_code == 404
    assert client.get("/../secret").status_code in (200, 404)


def test_uncertainty_endpoint(client: TestClient) -> None:
    config = _config(client)
    imported = _import_example(client, config["id"])
    base = f"/api/v1/configurations/{config['id']}"
    nominal = client.get(f"{base}/result", params={"rho": 1000}).json()
    response = client.get(f"{base}/uncertainty", params={"rho": 1000, "samples": 2000})
    assert response.status_code == 200, response.text
    u = response.json()
    assert u["samples"] == 2000
    assert u["net_buoyancy_kg"]["nominal"] == pytest.approx(nominal["net_buoyancy_kg"])
    assert u["net_buoyancy_kg"]["sigma"] > 0
    ids = {c["id"] for c in imported["components"]}
    assert u["sensitivity"] and {s["component_id"] for s in u["sensitivity"]} <= ids
    assert len(u["sigmas"]) == sum(c["installed"] for c in imported["components"])
    assert client.get(f"{base}/uncertainty", params={"rho": 1000, "samples": 5}).status_code == 422


def test_excel_export_and_import(client: TestClient) -> None:
    source = _config(client, "R1")
    _import_example(client, source["id"])
    base = f"/api/v1/configurations/{source['id']}"
    exported = client.get(f"{base}/export.xlsx")
    assert exported.status_code == 200
    assert exported.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert "filename*=UTF-8''R1_base.xlsx" in exported.headers["content-disposition"]

    target = _config(client, "R2")
    files = {"file": ("cualquier_nombre.bin", exported.content, "application/octet-stream")}
    preview = client.post(f"/api/v1/configurations/{target['id']}/import/preview", files=files)
    assert preview.status_code == 200 and preview.json()["ok"], preview.text
    applied = client.post(f"/api/v1/configurations/{target['id']}/import", files=files)
    assert applied.status_code == 200, applied.text
    assert applied.json()["content_hash"] == client.get(base).json()["content_hash"]

    template = client.get("/api/v1/template.xlsx")
    assert template.status_code == 200 and template.content.startswith(b"PK")
