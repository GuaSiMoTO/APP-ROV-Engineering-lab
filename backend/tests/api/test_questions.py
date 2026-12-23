"""Preguntas para el técnico (incremento 12)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from rovlab.api.main import create_app

API = "/api/v1"
ADMIN = {"username": "admin", "password": "contraseña-larga"}


@pytest.fixture
def app(tmp_path: Path) -> FastAPI:
    return create_app(data_dir=tmp_path, serve_frontend=False)


@pytest.fixture
def admin(app: FastAPI) -> TestClient:
    c = TestClient(app)
    assert c.post(f"{API}/auth/setup", json=ADMIN).status_code == 201
    return c


def _viewer(app: FastAPI, admin: TestClient) -> TestClient:
    body = {"username": "tecnico", "password": "otra-contraseña", "role": "viewer"}
    assert admin.post(f"{API}/users", json=body).status_code == 201
    c = TestClient(app)
    r = c.post(f"{API}/auth/login", json={"username": "tecnico", "password": body["password"]})
    assert r.status_code == 200, r.text
    return c


def test_the_migration_creates_the_open_questions(admin: TestClient) -> None:
    questions = admin.get(f"{API}/questions").json()
    assert [q["code"] for q in questions] == [f"Q{i}" for i in range(2, 10)]
    assert all(q["status"] == "open" and q["answers"] == [] for q in questions)
    assert "babor" in questions[3]["text"]  # Q5


def test_anyone_can_answer_but_only_editors_change_questions(
    app: FastAPI, admin: TestClient
) -> None:
    viewer = _viewer(app, admin)
    q5 = next(q for q in viewer.get(f"{API}/questions").json() if q["code"] == "Q5")
    r = viewer.post(f"{API}/questions/{q5['id']}/answers", json={"text": "  X va a babor.  "})
    assert r.status_code == 201, r.text
    answered = r.json()
    assert answered["status"] == "answered"
    assert answered["answers"][0]["text"] == "X va a babor."
    assert answered["answers"][0]["answered_by"] == "tecnico"
    assert viewer.post(f"{API}/questions", json={"text": "¿Algo?"}).status_code == 403
    assert (
        viewer.patch(f"{API}/questions/{q5['id']}", json={"status": "resolved"}).status_code == 403
    )

    resolved = admin.patch(f"{API}/questions/{q5['id']}", json={"status": "resolved"})
    assert resolved.status_code == 200 and resolved.json()["status"] == "resolved"
    assert admin.delete(f"{API}/questions/{q5['id']}").status_code == 409


def test_create_edit_delete_and_markdown(admin: TestClient) -> None:
    rov = admin.post(f"{API}/rovs", json={"code": "R10", "name": "10inchRov"}).json()
    r = admin.post(
        f"{API}/questions",
        json={"text": "¿Cuánto pesa el tether?", "why": "Carga externa", "rov_id": rov["id"]},
    )
    assert r.status_code == 201, r.text
    q = r.json()
    assert q["code"] == "Q10" and q["rov_code"] == "R10" and q["created_by"] == "admin"
    edited = admin.patch(f"{API}/questions/{q['id']}", json={"hint": "Cargas externas"}).json()
    assert edited["hint"] == "Cargas externas" and edited["status"] == "open"
    admin.post(f"{API}/questions/{q['id']}/answers", json={"text": "Unos 300 g por metro"})

    md = admin.get(f"{API}/questions.md")
    assert md.status_code == 200 and "attachment" in md.headers["content-disposition"]
    text = md.text
    assert "## Q10 · R10 (respondida)" in text and "Unos 300 g por metro" in text
    assert "## Q2 (abierta)" in text and "Sin respuesta." in text

    other = admin.post(f"{API}/questions", json={"text": "¿Borrable?"}).json()
    assert admin.delete(f"{API}/questions/{other['id']}").status_code == 204
    assert admin.post(f"{API}/questions", json={"text": "x", "rov_id": 999}).status_code == 404
