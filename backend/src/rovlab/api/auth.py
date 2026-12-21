"""Cuentas locales: contraseñas con argon2, sesión por cookie y roles admin/editor/viewer.

El token de sesión es aleatorio y va en una cookie HttpOnly; en la base de datos solo se
guarda su SHA-256. La sesión caduca tras `SESSION_DAYS` días sin uso.
"""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from rovlab.db.models import Role, User, UserSession

COOKIE_NAME = "rovlab_session"
SESSION_DAYS = 30
MIN_PASSWORD_LENGTH = 8

_hasher = PasswordHasher()


# --- utilidades ---------------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime) -> datetime:
    """SQLite devuelve fechas sin zona horaria; todas se guardan en UTC."""
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def check_password_strength(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"La contraseña debe tener al menos {MIN_PASSWORD_LENGTH} caracteres")


def verify_password(user: User, password: str) -> bool:
    try:
        _hasher.verify(user.password_hash, password)
    except (VerificationError, InvalidHashError):
        return False
    return True


def normalize_username(username: str) -> str:
    return username.strip().lower()


def create_user(
    session: Session, username: str, password: str, role: Role, display_name: str = ""
) -> User:
    """Crea un usuario (sin commit). Lanza ValueError si los datos no son válidos."""
    name = normalize_username(username)
    if not name or not all(ch.isalnum() or ch in "._-" for ch in name):
        raise ValueError("El usuario solo admite letras, números, «.», «_» y «-»")
    if session.scalar(select(User.id).where(User.username == name)) is not None:
        raise ValueError(f"Ya existe el usuario «{name}»")
    check_password_strength(password)
    user = User(
        username=name,
        display_name=display_name.strip() or name,
        password_hash=hash_password(password),
        role=role,
    )
    session.add(user)
    return user


def set_password(user: User, password: str) -> None:
    check_password_strength(password)
    user.password_hash = hash_password(password)


def user_count(session: Session) -> int:
    return session.scalar(select(func.count(User.id))) or 0


def active_admins(session: Session) -> int:
    query = select(func.count(User.id)).where(User.role == Role.ADMIN, User.active.is_(True))
    return session.scalar(query) or 0


def start_session(session: Session, user: User, response: Response) -> None:
    token = secrets.token_urlsafe(32)
    now = _now()
    session.add(
        UserSession(
            token_hash=_token_hash(token),
            user_id=user.id,
            created_at=now,
            last_seen_at=now,
            expires_at=now + timedelta(days=SESSION_DAYS),
        )
    )
    user.last_login_at = now
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=SESSION_DAYS * 24 * 3600,
        httponly=True,
        samesite="lax",
        path="/",
    )


def end_sessions(session: Session, user: User) -> None:
    for s in list(user.sessions):
        session.delete(s)


# --- dependencias -------------------------------------------------------------------------


def get_session(request: Request) -> Iterator[Session]:
    """Una sesión de base de datos por petición, compartida por todas las dependencias."""
    with request.app.state.session_factory() as session:
        yield session


DbDep = Annotated[Session, Depends(get_session)]


def optional_user(request: Request, session: DbDep) -> User | None:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    row = session.scalar(select(UserSession).where(UserSession.token_hash == _token_hash(token)))
    if row is None:
        return None
    now = _now()
    if _aware(row.expires_at) < now or not row.user.active:
        session.delete(row)
        session.commit()
        return None
    # Caducidad deslizante: cada uso renueva el plazo (se escribe como mucho una vez por hora)
    if now - _aware(row.last_seen_at) > timedelta(hours=1):
        row.last_seen_at = now
        row.expires_at = now + timedelta(days=SESSION_DAYS)
        session.commit()
    return row.user


def require_user(user: Annotated[User | None, Depends(optional_user)]) -> User:
    if user is None:
        raise HTTPException(401, "Inicia sesión para continuar")
    return user


def require_editor(user: Annotated[User, Depends(require_user)]) -> str:
    """Para las operaciones que modifican datos. Devuelve el nombre para la auditoría."""
    if user.role == Role.VIEWER:
        raise HTTPException(403, "Tu usuario es de solo consulta")
    return user.username


def require_admin(user: Annotated[User, Depends(require_user)]) -> User:
    if user.role != Role.ADMIN:
        raise HTTPException(403, "Solo un administrador puede hacer esto")
    return user


# --- esquemas -----------------------------------------------------------------------------


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    display_name: str
    role: Role
    active: bool
    created_at: datetime
    last_login_at: datetime | None


class AuthStatus(BaseModel):
    setup_required: bool
    user: UserOut | None


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=200)


class SetupIn(LoginIn):
    display_name: str = ""


class PasswordChangeIn(BaseModel):
    current_password: str
    new_password: str = Field(max_length=200)


class UserIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    display_name: str = ""
    password: str = Field(max_length=200)
    role: Role = Role.EDITOR


class UserPatch(BaseModel):
    display_name: str | None = None
    role: Role | None = None
    active: bool | None = None
    password: str | None = Field(default=None, max_length=200)


# --- endpoints ----------------------------------------------------------------------------

router = APIRouter(prefix="/api/v1")


@router.get("/auth/status", response_model=AuthStatus)
def auth_status(session: DbDep, user: Annotated[User | None, Depends(optional_user)]) -> AuthStatus:
    return AuthStatus(
        setup_required=user_count(session) == 0,
        user=UserOut.model_validate(user) if user else None,
    )


@router.post("/auth/setup", response_model=UserOut, status_code=201)
def setup(body: SetupIn, response: Response, session: DbDep) -> User:
    """Crea el primer administrador. Solo funciona mientras no haya ningún usuario."""
    if user_count(session) > 0:
        raise HTTPException(409, "Ya hay usuarios: inicia sesión")
    try:
        user = create_user(session, body.username, body.password, Role.ADMIN, body.display_name)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    session.flush()
    start_session(session, user, response)
    session.commit()
    return user


@router.post("/auth/login", response_model=UserOut)
def login(body: LoginIn, response: Response, session: DbDep) -> User:
    user = session.scalar(select(User).where(User.username == normalize_username(body.username)))
    if user is None or not user.active or not verify_password(user, body.password):
        raise HTTPException(401, "Usuario o contraseña incorrectos")
    if _hasher.check_needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    start_session(session, user, response)
    session.commit()
    return user


@router.post("/auth/logout", status_code=204)
def logout(request: Request, session: DbDep) -> Response:
    token = request.cookies.get(COOKIE_NAME)
    if token:
        row = session.scalar(
            select(UserSession).where(UserSession.token_hash == _token_hash(token))
        )
        if row is not None:
            session.delete(row)
            session.commit()
    response = Response(status_code=204)
    response.delete_cookie(COOKIE_NAME, path="/")
    return response


@router.get("/me", response_model=UserOut)
def me(user: Annotated[User, Depends(require_user)]) -> User:
    return user


@router.post("/me/password", status_code=204)
def change_password(
    body: PasswordChangeIn,
    request: Request,
    session: DbDep,
    current: Annotated[User, Depends(require_user)],
) -> Response:
    user = session.get(User, current.id)
    assert user is not None
    if not verify_password(user, body.current_password):
        raise HTTPException(403, "La contraseña actual no es correcta")
    try:
        set_password(user, body.new_password)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    # Cierra las demás sesiones; conserva la actual
    token_hash = _token_hash(request.cookies.get(COOKIE_NAME, ""))
    for s in list(user.sessions):
        if s.token_hash != token_hash:
            session.delete(s)
    session.commit()
    return Response(status_code=204)


@router.get("/users", response_model=list[UserOut])
def list_users(session: DbDep, _admin: Annotated[User, Depends(require_admin)]) -> list[User]:
    return list(session.scalars(select(User).order_by(User.username)))


@router.post("/users", response_model=UserOut, status_code=201)
def add_user(body: UserIn, session: DbDep, _admin: Annotated[User, Depends(require_admin)]) -> User:
    try:
        user = create_user(session, body.username, body.password, body.role, body.display_name)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    session.commit()
    return user


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    body: UserPatch,
    session: DbDep,
    _admin: Annotated[User, Depends(require_admin)],
) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise HTTPException(404, "El usuario no existe")
    was_admin = user.role == Role.ADMIN and user.active
    if body.display_name is not None:
        user.display_name = body.display_name.strip() or user.username
    if body.role is not None:
        user.role = body.role
    if body.active is not None:
        user.active = body.active
        if not body.active:
            end_sessions(session, user)
    if body.password:
        try:
            set_password(user, body.password)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        end_sessions(session, user)
    session.flush()
    if was_admin and active_admins(session) == 0:
        session.rollback()
        raise HTTPException(409, "Tiene que quedar al menos un administrador activo")
    session.commit()
    return user
