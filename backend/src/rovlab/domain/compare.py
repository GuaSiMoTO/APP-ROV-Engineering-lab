"""Comparación de configuraciones (escenarios A/B/C…), componente a componente.

Los componentes se emparejan por nombre: una configuración derivada conserva los nombres de
la original. Si un nombre se repite dentro de una configuración, se empareja por orden de
aparición («Plomo», «Plomo #2»…). La primera configuración es la referencia (A).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from rovlab.physics.model import Component, RovConfiguration

COMPARED_FIELDS = (
    "installed",
    "quantity",
    "mass_kg",
    "volume_m3",
    "displacement_type",
    "cg_m",
    "cb_m",
    "group",
    "compression",
)


class DiffStatus(StrEnum):
    SAME = "same"
    CHANGED = "changed"  # está en todas, con algún campo distinto
    ADDED = "added"  # no está en A
    REMOVED = "removed"  # está en A y falta en alguna otra


@dataclass(frozen=True, slots=True)
class ComponentDiff:
    key: str
    name: str
    indexes: tuple[int | None, ...]
    """Índice del componente en cada configuración (None si no está)."""
    changed_fields: tuple[str, ...]
    status: DiffStatus


def _keys(components: Sequence[Component]) -> list[str]:
    seen: dict[str, int] = {}
    keys: list[str] = []
    for c in components:
        n = seen.get(c.name, 0) + 1
        seen[c.name] = n
        keys.append(c.name if n == 1 else f"{c.name} #{n}")
    return keys


def _value(c: Component, field: str) -> object:
    if field == "cb_m":
        return c.effective_cb_m
    return getattr(c, field)


def _equal(a: object, b: object) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)
    if isinstance(a, tuple) and isinstance(b, tuple):
        return len(a) == len(b) and all(_equal(x, y) for x, y in zip(a, b, strict=True))  # pyright: ignore[reportUnknownArgumentType, reportUnknownVariableType]
    return a == b


def compare_configurations(configs: Sequence[RovConfiguration]) -> list[ComponentDiff]:
    """Diferencias de componentes respecto a la primera configuración.

    Orden: los de A en su orden y después los añadidos, en orden de aparición.
    """
    if len(configs) < 2:
        raise ValueError("Hacen falta al menos dos configuraciones")
    maps: list[dict[str, int]] = []
    order: list[str] = []
    names: dict[str, str] = {}
    for config in configs:
        keys = _keys(config.components)
        maps.append({k: i for i, k in enumerate(keys)})
        for k, c in zip(keys, config.components, strict=True):
            if k not in names:
                names[k] = c.name
                order.append(k)

    diffs: list[ComponentDiff] = []
    for key in order:
        indexes = tuple(m.get(key) for m in maps)
        present = [(ci, i) for ci, i in enumerate(indexes) if i is not None]
        changed: list[str] = []
        for field in COMPARED_FIELDS:
            values = [_value(configs[ci].components[i], field) for ci, i in present]
            if any(not _equal(values[0], v) for v in values[1:]):
                changed.append(field)
        if indexes[0] is None:
            status = DiffStatus.ADDED
        elif any(i is None for i in indexes):
            status = DiffStatus.REMOVED
        elif changed:
            status = DiffStatus.CHANGED
        else:
            status = DiffStatus.SAME
        diffs.append(ComponentDiff(key, names[key], indexes, tuple(changed), status))
    return diffs
