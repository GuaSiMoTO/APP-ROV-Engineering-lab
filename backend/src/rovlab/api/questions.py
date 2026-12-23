"""Preguntas para el técnico y sus respuestas (incremento 12).

Cualquier usuario con sesión puede responder (también con el rol de solo consulta: la
respuesta no cambia ningún dato de cálculo). Crear, cambiar y borrar preguntas exige rol
editor. Se pueden descargar en Markdown para pasarlas a la documentación.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from rovlab.api.auth import get_session, require_editor, require_user
from rovlab.api.routes import _attachment, _audit, _commit, _not_found
from rovlab.db.models import Question, QuestionAnswer, QuestionStatus, Rov, User

router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_user)])
SessionDep = Annotated[Session, Depends(get_session)]
EditorDep = Annotated[str, Depends(require_editor)]
UserDep = Annotated[User, Depends(require_user)]

Status = Literal["open", "answered", "resolved"]
STATUS_LABEL = {"open": "abierta", "answered": "respondida", "resolved": "resuelta"}


class AnswerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    text: str
    answered_by: str
    answered_at: datetime


class QuestionOut(BaseModel):
    id: int
    code: str
    rov_id: int | None
    rov_code: str | None
    text: str
    why: str
    hint: str
    status: Status
    sort_order: int
    created_by: str
    created_at: datetime
    updated_at: datetime
    answers: list[AnswerOut]


class QuestionIn(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    why: str = Field("", max_length=5000)
    hint: str = Field("", max_length=2000)
    rov_id: int | None = None


class QuestionPatch(BaseModel):
    text: str | None = Field(None, min_length=1, max_length=5000)
    why: str | None = Field(None, max_length=5000)
    hint: str | None = Field(None, max_length=2000)
    status: Status | None = None


class AnswerIn(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)


def _out(q: Question, rov_codes: dict[int, str]) -> QuestionOut:
    return QuestionOut(
        id=q.id,
        code=q.code,
        rov_id=q.rov_id,
        rov_code=None if q.rov_id is None else rov_codes.get(q.rov_id),
        text=q.text,
        why=q.why,
        hint=q.hint,
        status=q.status,  # type: ignore[arg-type]
        sort_order=q.sort_order,
        created_by=q.created_by,
        created_at=q.created_at,
        updated_at=q.updated_at,
        answers=[AnswerOut.model_validate(a) for a in q.answers],
    )


def _rov_codes(session: Session) -> dict[int, str]:
    return {r.id: r.code for r in session.scalars(select(Rov))}


def _get(session: Session, question_id: int) -> Question:
    q = session.get(Question, question_id)
    if q is None:
        raise _not_found("La pregunta")
    return q


def _all(session: Session) -> list[Question]:
    return list(session.scalars(select(Question).order_by(Question.sort_order, Question.id)))


def _next_code(session: Session) -> str:
    numbers = [
        int(m.group(1))
        for code in session.scalars(select(Question.code))
        if (m := re.fullmatch(r"Q(\d+)", code))
    ]
    return f"Q{max(numbers, default=1) + 1}"


@router.get("/questions", response_model=list[QuestionOut])
def list_questions(session: SessionDep) -> list[QuestionOut]:
    codes = _rov_codes(session)
    return [_out(q, codes) for q in _all(session)]


@router.post("/questions", response_model=QuestionOut, status_code=201)
def create_question(body: QuestionIn, session: SessionDep, user: EditorDep) -> QuestionOut:
    if body.rov_id is not None and session.get(Rov, body.rov_id) is None:
        raise _not_found("El ROV")
    last = max((q.sort_order for q in _all(session)), default=-1)
    q = Question(
        code=_next_code(session),
        rov_id=body.rov_id,
        text=body.text.strip(),
        why=body.why.strip(),
        hint=body.hint.strip(),
        sort_order=last + 1,
        created_by=user,
    )
    session.add(q)
    session.flush()
    _audit(session, user, "question", q.id, "create", {"code": q.code}, rov_id=q.rov_id)
    _commit(session)
    return _out(q, _rov_codes(session))


@router.patch("/questions/{question_id}", response_model=QuestionOut)
def update_question(
    question_id: int, body: QuestionPatch, session: SessionDep, user: EditorDep
) -> QuestionOut:
    q = _get(session, question_id)
    changes = body.model_dump(exclude_none=True)
    for key, value in changes.items():
        setattr(q, key, value.strip() if isinstance(value, str) and key != "status" else value)
    _audit(session, user, "question", q.id, "update", {"code": q.code, **changes}, rov_id=q.rov_id)
    _commit(session)
    return _out(q, _rov_codes(session))


@router.delete("/questions/{question_id}", status_code=204)
def delete_question(question_id: int, session: SessionDep, user: EditorDep) -> Response:
    q = _get(session, question_id)
    if q.answers:
        raise HTTPException(409, "La pregunta tiene respuestas: márcala como resuelta")
    _audit(session, user, "question", q.id, "delete", {"code": q.code}, rov_id=q.rov_id)
    session.delete(q)
    _commit(session)
    return Response(status_code=204)


@router.post("/questions/{question_id}/answers", response_model=QuestionOut, status_code=201)
def answer_question(
    question_id: int, body: AnswerIn, session: SessionDep, user: UserDep
) -> QuestionOut:
    q = _get(session, question_id)
    q.answers.append(QuestionAnswer(text=body.text.strip(), answered_by=user.username))
    if q.status == QuestionStatus.OPEN.value:
        q.status = QuestionStatus.ANSWERED.value
    _audit(session, user.username, "question", q.id, "answer", {"code": q.code}, rov_id=q.rov_id)
    _commit(session)
    return _out(q, _rov_codes(session))


def questions_markdown(questions: list[QuestionOut]) -> str:
    """Las preguntas con sus respuestas, en Markdown (para la documentación)."""
    lines = ["# Preguntas para el técnico", ""]
    for q in questions:
        rov = f" · {q.rov_code}" if q.rov_code else ""
        lines += [f"## {q.code}{rov} ({STATUS_LABEL[q.status]})", "", q.text, ""]
        if q.why:
            lines += [f"*Por qué importa:* {q.why}", ""]
        if q.hint:
            lines += [f"*Dónde se aplica:* {q.hint}", ""]
        if not q.answers:
            lines += ["Sin respuesta.", ""]
        for a in q.answers:
            when = a.answered_at.astimezone().strftime("%d/%m/%Y %H:%M")
            lines += [f"**{a.answered_by}, {when}:**", "", a.text, ""]
    return "\n".join(lines)


@router.get("/questions.md")
def download_questions(session: SessionDep) -> Response:
    codes = _rov_codes(session)
    text = questions_markdown([_out(q, codes) for q in _all(session)])
    return Response(
        content=text.encode("utf-8"),
        media_type="text/markdown; charset=utf-8",
        headers=_attachment("preguntas-para-el-tecnico.md"),
    )
