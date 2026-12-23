"""Línea temporal de un ROV (incremento 4): configuraciones, ensayos, informes y cambios.

Se construye con la auditoría. Las ediciones seguidas de la misma persona sobre la misma
configuración (componentes, cargas) o el mismo ensayo (mediciones, adjuntos) se agrupan en
una sola entrada, para que la línea se pueda leer.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from rovlab.api.auth import get_session, require_user
from rovlab.api.routes import _get_rov  # pyright: ignore[reportPrivateUsage]
from rovlab.db.models import AuditEvent, Configuration, Report, TestSession

router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_user)])
SessionDep = Annotated[Session, Depends(get_session)]

GROUP_WINDOW = timedelta(minutes=30)
"""Dos ediciones se agrupan si entre una y otra pasa menos de esto."""

EventKind = Literal[
    "rov", "configuration", "freeze", "edit", "test_session", "measurements", "report", "other"
]


class TimelineEntry(BaseModel):
    at: datetime
    """Momento de la última acción agrupada."""
    since: datetime
    """Momento de la primera (igual que `at` si no hay agrupación)."""
    user: str
    kind: EventKind
    action: str
    title: str
    count: int = 1
    configuration_id: int | None = None
    configuration_exists: bool = False
    test_session_id: int | None = None
    report_id: int | None = None


_GROUPED = {"component", "external_load", "measurement", "attachment"}


def _group_key(e: AuditEvent) -> tuple[str, str, int | None] | None:
    if e.entity in ("component", "external_load"):
        return ("edit", e.user, e.configuration_id)
    if e.entity in ("measurement", "attachment"):
        session_id = e.diff.get("session_id")
        return ("measurements", e.user, session_id if isinstance(session_id, int) else None)
    return None


def _counts(events: list[AuditEvent]) -> str:
    """«3 componentes añadidos, 2 cambiados» y similares."""
    names = {
        "component": ("componente", "componentes"),
        "external_load": ("carga", "cargas"),
        "measurement": ("medición", "mediciones"),
        "attachment": ("adjunto", "adjuntos"),
    }
    verbs = {"create": "añadid", "update": "cambiad", "delete": "borrad"}
    feminine = {"external_load", "measurement"}
    tally: dict[tuple[str, str], int] = {}
    for e in events:
        tally[(e.entity, e.action)] = tally.get((e.entity, e.action), 0) + 1
    parts: list[str] = []
    for (entity, action), n in tally.items():
        one, many = names.get(entity, (entity, entity))
        ending = ("a" if entity in feminine else "o") + ("s" if n > 1 else "")
        parts.append(f"{n} {one if n == 1 else many} {verbs.get(action, action)}{ending}")
    return ", ".join(parts)


def _title(
    e: AuditEvent,
    config_name: str,
    session_names: dict[int, str],
    config_names: dict[int, str],
) -> tuple[EventKind, str]:
    d: dict[str, Any] = e.diff
    name = f"«{config_name}»"
    if e.entity == "rov":
        if e.action == "create":
            return "rov", "ROV dado de alta"
        if e.action == "solver-settings":
            return "rov", "Ajustes del solver (puntos de montaje y piezas movibles) cambiados"
        fields = ", ".join(d) if d else ""
        return "rov", f"Datos del ROV cambiados{f' ({fields})' if fields else ''}"
    if e.entity == "configuration":
        parent_id = d.get("parent_id")
        parent = config_names.get(parent_id, f"#{parent_id}") if isinstance(parent_id, int) else ""
        match e.action:
            case "create":
                return "configuration", f"Configuración {name} creada"
            case "derive":
                return "configuration", f"{name} creada a partir de «{parent}»"
            case "scenario":
                how = "moviendo piezas en el 3D" if d.get("origin") == "3d" else "por el solver"
                return "configuration", f"Escenario {name} creado {how} a partir de «{parent}»"
            case "corrected":
                return "configuration", f"{name} creada con las correcciones de un ensayo"
            case "freeze":
                reason = d.get("reason")
                return "freeze", f"{name} congelada" + (f" ({reason})" if reason else "")
            case "import":
                n = d.get("components", 0)
                return "edit", f"{name}: importados {n} componentes de {d.get('filename', '')}"
            case "shapes":
                n = d.get("matched", 0)
                return "edit", f"{name}: formas de {n} componentes importadas"
            case "shapes_removed":
                return "edit", f"{name}: formas quitadas"
            case "workshop":
                n = len(d.get("measurements", []))
                return (
                    "configuration",
                    f"{name} creada con {n} medida{'s' if n != 1 else ''} del taller "
                    f"a partir de «{parent}»",
                )
            case "step_import":
                n = d.get("components", 0)
                step = d.get("filename", "")
                return "edit", f"{name}: {n} componentes importados del STEP «{step}»"
            case "delete":
                return "configuration", f"Configuración «{d.get('name', config_name)}» borrada"
            case _:
                return "edit", f"{name}: datos de la configuración cambiados"
    if e.entity == "test_session":
        s = d.get("name") or session_names.get(e.entity_id, f"#{e.entity_id}")
        match e.action:
            case "create":
                return "test_session", f"Ensayo «{s}» registrado sobre {name}"
            case "delete":
                return "test_session", f"Ensayo «{s}» borrado"
            case _:
                return "test_session", f"Ensayo «{s}»: datos cambiados"
    if e.entity == "step_model":
        file = d.get("filename", "")
        match e.action:
            case "create":
                return "other", f"STEP «{file}» subido"
            case "generate":
                return "other", f"STEP «{file}»: componentes y formas generados"
            case "delete":
                return "other", f"STEP «{file}» borrado"
            case _:
                return "other", f"STEP «{file}» cambiado"
    if e.entity == "question":
        code = d.get("code", "")
        match e.action:
            case "create":
                return "other", f"Pregunta {code} añadida"
            case "answer":
                return "other", f"Pregunta {code} respondida"
            case "delete":
                return "other", f"Pregunta {code} borrada"
            case _:
                return "other", f"Pregunta {code} cambiada"
    if e.entity == "report":
        verb = "borrado" if e.action == "delete" else "generado"
        return "report", f"Informe «{d.get('title', '')}» {verb}"
    return "other", f"{e.entity} {e.action}"


@router.get("/rovs/{rov_id}/timeline", response_model=list[TimelineEntry])
def rov_timeline(
    rov_id: int, session: SessionDep, limit: Annotated[int, Query(ge=1, le=1000)] = 300
) -> list[TimelineEntry]:
    """Lo que ha pasado en el ROV, lo más reciente primero."""
    _get_rov(session, rov_id)
    events = list(
        session.scalars(
            select(AuditEvent).where(AuditEvent.rov_id == rov_id).order_by(AuditEvent.id)
        )
    )
    config_names: dict[int, str] = {
        cid: name
        for cid, name in session.execute(
            select(Configuration.id, Configuration.name).where(Configuration.rov_id == rov_id)
        )
    }
    existing = set(config_names)
    # nombres de lo ya borrado, tal como quedaron en la auditoría
    for e in events:
        if e.entity == "configuration" and e.entity_id not in config_names:
            name = e.diff.get("name")
            if isinstance(name, str):
                config_names[e.entity_id] = name
    session_names: dict[int, str] = {
        sid: name
        for sid, name in session.execute(
            select(TestSession.id, TestSession.name)
            .join(Configuration)
            .where(Configuration.rov_id == rov_id)
        )
    }
    existing_sessions = set(session_names)
    for e in events:
        if e.entity == "test_session" and e.entity_id not in session_names:
            name = e.diff.get("name")
            if isinstance(name, str):
                session_names[e.entity_id] = name
    existing_reports = set(session.scalars(select(Report.id).where(Report.rov_id == rov_id)))

    entries: list[TimelineEntry] = []
    groups: list[list[AuditEvent]] = []
    for e in events:
        key = _group_key(e)
        last = groups[-1] if groups else None
        if (
            key is not None
            and last is not None
            and _group_key(last[-1]) == key
            and e.at - last[-1].at < GROUP_WINDOW
        ):
            last.append(e)
        else:
            groups.append([e])

    for group in groups:
        first, last = group[0], group[-1]
        cid = first.configuration_id
        cname = config_names.get(cid, f"#{cid}") if cid is not None else ""
        entry = TimelineEntry(
            at=last.at,
            since=first.at,
            user=first.user,
            kind="other",
            action=first.action,
            title="",
            count=len(group),
            configuration_id=cid,
            configuration_exists=cid in existing,
        )
        if first.entity in _GROUPED:
            key = _group_key(first)
            sid = key[2] if key is not None else None
            if first.entity in ("measurement", "attachment"):
                s = session_names.get(sid, f"#{sid}") if sid is not None else "?"
                entry.kind = "measurements"
                entry.title = f"Ensayo «{s}»: {_counts(group)}"
                entry.test_session_id = sid if sid in existing_sessions else None
            else:
                entry.kind = "edit"
                entry.title = f"«{cname}»: {_counts(group)}"
        else:
            kind, title = _title(first, cname, session_names, config_names)
            entry.kind = kind
            entry.title = title
            if first.entity == "test_session" and first.entity_id in existing_sessions:
                entry.test_session_id = first.entity_id
            if first.entity == "report" and first.entity_id in existing_reports:
                entry.report_id = first.entity_id
        entries.append(entry)
    entries.reverse()
    return entries[:limit]
