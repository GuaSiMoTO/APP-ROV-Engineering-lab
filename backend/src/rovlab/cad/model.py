"""Datos extraídos de un STEP, independientes de OpenCascade (serializables a JSON).

Coordenadas en el marco del CAD y en metros; el paso al marco del ROV se hace después
(ver `rovlab.cad.frames`).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from rovlab.physics import Vec3

# Se sube cuando cambia lo que se extrae o cómo: invalida la caché.
EXTRACTOR_VERSION = "1"

_CONFIG_SUFFIXES = ("_predeterminado", "_default")


def clean_name(raw: str, root_name: str = "") -> str:
    """Nombre legible de un producto SolidWorks exportado a STEP.

    'BR-101052-300_RevB^POD_PMMA_Assem'          -> 'BR-101052-300_RevB'
    'Trasera_V3_^10inchRov_Predeterminado'        -> 'Trasera_V3'
    'DelanteraMedia_10inchROV_Predeterminado'     -> 'DelanteraMedia'
    """
    name = raw.split("^", 1)[0].strip()
    lowered = name.lower()
    for suffix in _CONFIG_SUFFIXES:
        if lowered.endswith(suffix):
            name = name[: -len(suffix)]
            lowered = name.lower()
    if root_name and lowered.endswith("_" + root_name.lower()) and len(name) > len(root_name) + 1:
        name = name[: -len(root_name) - 1]
    name = re.sub(r"_+$", "", name).strip()
    return name or raw.strip()


@dataclass(frozen=True, slots=True)
class CadPart:
    """Pieza (sólido) colocada en el ensamblaje.

    `path` es 'Conjunto/Pieza' dentro de un subconjunto, o el nombre del componente si
    el componente de primer nivel es una sola pieza.
    """

    path: str
    volume_m3: float
    centroid_m: Vec3


@dataclass(frozen=True, slots=True)
class CadComponent:
    """Ocurrencia de primer nivel del ensamblaje (una pieza o un subconjunto)."""

    id: str  # único: 'CHT200 thruster #2' si el nombre se repite
    name: str
    parts: tuple[CadPart, ...]

    @property
    def is_assembly(self) -> bool:
        return len(self.parts) != 1 or self.parts[0].path != self.name

    @property
    def volume_m3(self) -> float:
        return math.fsum(p.volume_m3 for p in self.parts)

    @property
    def centroid_m(self) -> Vec3:
        return volume_weighted_centroid(self.parts)


@dataclass(frozen=True, slots=True)
class Envelope:
    """Volumen encerrado por la superficie exterior de un componente (cavidades rellenas)."""

    component_id: str
    volume_m3: float
    centroid_m: Vec3
    voxel_m: float
    closing_m: float
    contains: tuple[str, ...]  # componentes cuyo centroide geométrico queda dentro


@dataclass(frozen=True, slots=True)
class CadModel:
    source_name: str
    sha256: str
    root_name: str
    components: tuple[CadComponent, ...]
    warnings: tuple[str, ...] = ()

    def component(self, component_id: str) -> CadComponent:
        for c in self.components:
            if c.id == component_id:
                return c
        raise KeyError(component_id)


def volume_weighted_centroid(parts: tuple[CadPart, ...] | list[CadPart]) -> Vec3:
    total = math.fsum(p.volume_m3 for p in parts)
    if total <= 0:
        return (0.0, 0.0, 0.0)
    return (
        math.fsum(p.volume_m3 * p.centroid_m[0] for p in parts) / total,
        math.fsum(p.volume_m3 * p.centroid_m[1] for p in parts) / total,
        math.fsum(p.volume_m3 * p.centroid_m[2] for p in parts) / total,
    )


def unique_ids(names: list[str]) -> list[str]:
    """Añade '#n' a los nombres repetidos, en orden de aparición."""
    totals: dict[str, int] = {}
    for n in names:
        totals[n] = totals.get(n, 0) + 1
    seen: dict[str, int] = {}
    out: list[str] = []
    for n in names:
        if totals[n] == 1:
            out.append(n)
        else:
            seen[n] = seen.get(n, 0) + 1
            out.append(f"{n} #{seen[n]}")
    return out


# --- JSON -----------------------------------------------------------------------------


def _vec(v: Any) -> Vec3:
    return (float(v[0]), float(v[1]), float(v[2]))


def model_to_dict(model: CadModel) -> dict[str, Any]:
    return {
        "extractor_version": EXTRACTOR_VERSION,
        "source_name": model.source_name,
        "sha256": model.sha256,
        "root_name": model.root_name,
        "warnings": list(model.warnings),
        "components": [
            {
                "id": c.id,
                "name": c.name,
                "parts": [
                    {"path": p.path, "volume_m3": p.volume_m3, "centroid_m": list(p.centroid_m)}
                    for p in c.parts
                ],
            }
            for c in model.components
        ],
    }


def model_from_dict(data: dict[str, Any]) -> CadModel:
    return CadModel(
        source_name=data["source_name"],
        sha256=data["sha256"],
        root_name=data["root_name"],
        warnings=tuple(data.get("warnings", ())),
        components=tuple(
            CadComponent(
                id=c["id"],
                name=c["name"],
                parts=tuple(
                    CadPart(p["path"], float(p["volume_m3"]), _vec(p["centroid_m"]))
                    for p in c["parts"]
                ),
            )
            for c in data["components"]
        ),
    )


def envelope_to_dict(env: Envelope) -> dict[str, Any]:
    return {
        "extractor_version": EXTRACTOR_VERSION,
        "component_id": env.component_id,
        "volume_m3": env.volume_m3,
        "centroid_m": list(env.centroid_m),
        "voxel_m": env.voxel_m,
        "closing_m": env.closing_m,
        "contains": list(env.contains),
    }


def envelope_from_dict(data: dict[str, Any]) -> Envelope:
    return Envelope(
        component_id=data["component_id"],
        volume_m3=float(data["volume_m3"]),
        centroid_m=_vec(data["centroid_m"]),
        voxel_m=float(data["voxel_m"]),
        closing_m=float(data["closing_m"]),
        contains=tuple(data["contains"]),
    )
