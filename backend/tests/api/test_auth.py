from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rovlab.api.auth import COOKIE_NAME
from rovlab.api.main import create_app
from rovlab.db.models import UserSession

API = "/api/v1"
ADMIN = {"username": "Admin", "password": "contraseña-larga"}


@pytest.fixture
def app(tmp_path: Path):  # type: ignore[no-untyped-def]
    return create_app(data_dir=tmp_path, serve_frontend=False)


@pytest.fixture
def anon(app) -> TestClient:  # type: ignore[no-untyped-def]
    return TestClient(app)


@pytest.fixture
def admin(app) -> TestClient:  # type: ignore[no-untyped-def]
    c = TestClient(app)
    assert c.post(f"{API}/auth/setup", json=ADMIN).status_code == 201
    return c


def _login(app, username: str, password: str) -> TestClient:  # type: ignore[no-untyped-def]
    c = TestClient(app)
    r = c.post(f"{API}/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return c


def _add_user(admin: TestClient, username: str, role: str) -> None:
    body = {"username": username, "password": "otra-contraseña", "role": role}
    r = admin.post(f"{API}/users", json=body)
    assert r.status_code == 201, r.text


def test_first_run_requires_setup_and_setup_only_works_once(anon: TestClient) -> None:
    status = anon.get(f"{API}/auth/status").json()
    assert status == {"setup_required": True, "user": None}
    assert anon.get(f"{API}/rovs").status_code == 401
    assert anon.get(f"{API}/health").status_code == 200

    short = anon.post(f"{API}/auth/setup", json={"username": "a", "password": "corta"})
    assert short.status_code == 422
    created = anon.post(f"{API}/auth/setup", json=ADMIN)
    assert created.status_code == 201
    assert created.json()["username"] == "admin"  # se normaliza a minúsculas
    assert created.json()["role"] == "admin"
    assert anon.get(f"{API}/rovs").status_code == 200  # la cookie ya está puesta

    again = TestClient(anon.app).post(f"{API}/auth/setup", json=ADMIN)
    assert again.status_code == 409


def test_login_logout(admin: TestClient, app) -> None:  # type: ignore[no-untyped-def]
    bad = TestClient(app).post(f"{API}/auth/login", json={"username": "admin", "password": "x"})
    assert bad.status_code == 401
    unknown = {"username": "nadie", "password": ADMIN["password"]}
    assert TestClient(app).post(f"{API}/auth/login", json=unknown).status_code == 401

    c = _login(app, "ADMIN ", ADMIN["password"])
    assert c.get(f"{API}/me").json()["username"] == "admin"
    assert c.get(f"{API}/auth/status").json()["setup_required"] is False
    assert c.post(f"{API}/auth/logout").status_code == 204
    assert c.get(f"{API}/me").status_code == 401
    assert admin.get(f"{API}/me").status_code == 200  # las otras sesiones siguen


def test_the_cookie_holds_a_token_not_stored_in_clear(admin: TestClient, app) -> None:  # type: ignore[no-untyped-def]
    token = admin.cookies[COOKIE_NAME]
    with app.state.session_factory() as s:
        hashes = [row.token_hash for row in s.query(UserSession)]
    assert token not in hashes and len(hashes) == 1


def test_expired_session_is_rejected(admin: TestClient, app) -> None:  # type: ignore[no-untyped-def]
    with app.state.session_factory() as s:
        row = s.query(UserSession).one()
        row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        s.commit()
    assert admin.get(f"{API}/me").status_code == 401
    with app.state.session_factory() as s:
        assert s.query(UserSession).count() == 0


def test_viewer_can_read_but_not_write(admin: TestClient, app) -> None:  # type: ignore[no-untyped-def]
    rov = admin.post(f"{API}/rovs", json={"code": "R1", "name": "uno"}).json()
    _add_user(admin, "lector", "viewer")
    viewer = _login(app, "lector", "otra-contraseña")
    assert viewer.get(f"{API}/rovs").status_code == 200
    assert viewer.get(f"{API}/rovs/{rov['id']}").status_code == 200
    assert viewer.post(f"{API}/rovs", json={"code": "R2", "name": "dos"}).status_code == 403
    assert viewer.patch(f"{API}/rovs/{rov['id']}", json={"name": "x"}).status_code == 403
    assert viewer.get(f"{API}/users").status_code == 403


def test_audit_records_the_real_user(admin: TestClient, app) -> None:  # type: ignore[no-untyped-def]
    _add_user(admin, "tecnico", "editor")
    editor = _login(app, "tecnico", "otra-contraseña")
    rov = editor.post(f"{API}/rovs", json={"code": "R1", "name": "uno"}).json()
    config = editor.post(f"{API}/rovs/{rov['id']}/configurations", json={"name": "base"}).json()
    events = editor.get(f"{API}/configurations/{config['id']}/audit").json()
    assert events and {e["user"] for e in events} == {"tecnico"}
    assert editor.get(f"{API}/users").status_code == 403


def test_admin_manages_users(admin: TestClient, app) -> None:  # type: ignore[no-untyped-def]
    _add_user(admin, "tecnico", "editor")
    dup = admin.post(f"{API}/users", json={"username": "Tecnico", "password": "12345678"})
    assert dup.status_code == 422
    bad_name = admin.post(f"{API}/users", json={"username": "con espacio", "password": "12345678"})
    assert bad_name.status_code == 422
    users = {u["username"]: u for u in admin.get(f"{API}/users").json()}
    assert set(users) == {"admin", "tecnico"}

    editor = _login(app, "tecnico", "otra-contraseña")
    uid = users["tecnico"]["id"]
    # Desactivar cierra sus sesiones e impide volver a entrar
    assert admin.patch(f"{API}/users/{uid}", json={"active": False}).status_code == 200
    assert editor.get(f"{API}/me").status_code == 401
    body = {"username": "tecnico", "password": "otra-contraseña"}
    assert TestClient(app).post(f"{API}/auth/login", json=body).status_code == 401
    # Reactivar y poner otra contraseña
    r = admin.patch(f"{API}/users/{uid}", json={"active": True, "password": "nueva-contraseña"})
    assert r.status_code == 200
    _login(app, "tecnico", "nueva-contraseña")


def test_the_last_admin_cannot_be_removed(admin: TestClient) -> None:
    me = admin.get(f"{API}/me").json()
    r = admin.patch(f"{API}/users/{me['id']}", json={"role": "editor"})
    assert r.status_code == 409
    r = admin.patch(f"{API}/users/{me['id']}", json={"active": False})
    assert r.status_code == 409
    assert admin.get(f"{API}/me").json()["role"] == "admin"


def test_change_own_password_closes_other_sessions(admin: TestClient, app) -> None:  # type: ignore[no-untyped-def]
    other = _login(app, "admin", ADMIN["password"])
    wrong = {"current_password": "mal", "new_password": "nueva-contraseña"}
    assert admin.post(f"{API}/me/password", json=wrong).status_code == 403
    short = {"current_password": ADMIN["password"], "new_password": "corta"}
    assert admin.post(f"{API}/me/password", json=short).status_code == 422
    ok = {"current_password": ADMIN["password"], "new_password": "nueva-contraseña"}
    assert admin.post(f"{API}/me/password", json=ok).status_code == 204
    assert admin.get(f"{API}/me").status_code == 200
    assert other.get(f"{API}/me").status_code == 401
    _login(app, "admin", "nueva-contraseña")


def test_dates_are_returned_in_utc(admin: TestClient) -> None:
    me = admin.get(f"{API}/me").json()
    assert me["created_at"].endswith(("+00:00", "Z"))
    rov = admin.post(f"{API}/rovs", json={"code": "R1", "name": "uno"}).json()
    config = admin.post(f"{API}/rovs/{rov['id']}/configurations", json={"name": "b"}).json()
    events = admin.get(f"{API}/configurations/{config['id']}/audit").json()
    assert all(e["at"].endswith(("+00:00", "Z")) for e in events)
