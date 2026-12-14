"""Avisos que acompañan a un resultado (hipótesis no cumplidas, datos dudosos...)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Severity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


@dataclass(frozen=True, slots=True)
class Notice:
    """Aviso legible por el usuario.

    `code` es estable y sirve para tests y filtros; `message` está en español.
    `subject` identifica el componente afectado, si lo hay.
    """

    code: str
    severity: Severity
    message: str
    subject: str | None = None
