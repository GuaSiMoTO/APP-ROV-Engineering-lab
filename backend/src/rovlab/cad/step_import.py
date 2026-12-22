"""De un STEP y sus reglas al CSV de componentes y al `.rovformas` (incremento 11).

Es el proceso de `rovlab importar-step`, compartido con la importación desde la web (que lo
lanza en un proceso aparte, `rovlab.cad.step_worker`, porque OpenCascade no suelta el GIL
y bloquearía el servidor durante minutos).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from rovlab.cad.frames import AxesMap
from rovlab.cad.step_reader import StepSession
from rovlab.importers.shapes_file import ShapeEntry, shapes_file_bytes
from rovlab.importers.step_rules import (
    Resolution,
    Rule,
    components_csv_text,
    envelope_components,
    resolve,
)
from rovlab.physics import Vec3

# (hecho, total, qué) para una barra de progreso.
Stage = Callable[[int, int, str], None]


def _no_stage(done: int, total: int, label: str) -> None:
    return None


@dataclass(frozen=True, slots=True)
class StepImportOptions:
    voxel_mm: float = 1.0
    closing_mm: float = 3.0
    cell_mm: float = 4.0
    mesh_mm: float = 1.0
    shapes: bool = True
    meshes: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "voxel_mm": self.voxel_mm,
            "closing_mm": self.closing_mm,
            "cell_mm": self.cell_mm,
            "mesh_mm": self.mesh_mm,
            "shapes": self.shapes,
            "meshes": self.meshes,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> StepImportOptions:
        default = cls()
        return cls(
            voxel_mm=float(data.get("voxel_mm", default.voxel_mm)),
            closing_mm=float(data.get("closing_mm", default.closing_mm)),
            cell_mm=float(data.get("cell_mm", default.cell_mm)),
            mesh_mm=float(data.get("mesh_mm", default.mesh_mm)),
            shapes=bool(data.get("shapes", default.shapes)),
            meshes=bool(data.get("meshes", default.meshes)),
        )


@dataclass(frozen=True, slots=True)
class ShapeInfo:
    name: str
    cells: int
    volume_m3: float
    csv_volume_m3: float
    triangles: int | None
    broken_columns: int


@dataclass(slots=True)
class StepImportOutput:
    resolution: Resolution
    csv_text: str | None = None
    shapes_bytes: bytes | None = None
    shapes: list[ShapeInfo] = field(default_factory=lambda: list[ShapeInfo]())
    model_warnings: list[str] = field(default_factory=lambda: list[str]())


def run_step_import(
    session: StepSession,
    rules: list[Rule],
    axes: AxesMap,
    origin_cad_m: Vec3,
    options: StepImportOptions,
    stage: Stage = _no_stage,
    *,
    step_name: str | None = None,
) -> StepImportOutput:
    """Resuelve las reglas y, si no hay errores, genera el CSV y las formas.

    Lanza `StepError`, `VoxelError`, `InputError` u `OSError` si el STEP no se puede
    procesar; los errores de las reglas van en `resolution.errors` (y entonces no hay CSV).
    """
    model = session.model()
    envelope_ids = envelope_components(model, rules)
    stage(0, 1, "Envolventes")
    envelopes = {}
    for i, cid in enumerate(envelope_ids):
        stage(i, len(envelope_ids), f"Envolvente de '{cid}'")
        envelopes[cid] = session.envelope(
            cid, voxel_mm=options.voxel_mm, closing_mm=options.closing_mm
        )
    resolution = resolve(model, rules, envelopes, axes, origin_cad_m)
    out = StepImportOutput(resolution=resolution, model_warnings=list(model.warnings))
    if resolution.errors:
        return out
    out.csv_text = components_csv_text(resolution.components)
    if not options.shapes:
        return out

    with_shape = [c for c in resolution.components if c.cad_id]
    entries: list[ShapeEntry] = []
    for i, c in enumerate(with_shape):
        stage(i, len(with_shape), f"Forma de '{c.name}'")
        shape, broken = session.shape(
            c.cad_id,
            part_paths=None if c.shape_envelope else c.shape_parts,
            envelope=c.shape_envelope,
            cell_mm=options.cell_mm,
            voxel_mm=options.voxel_mm,
            closing_mm=options.closing_mm,
            axes=axes,
            origin_cad_m=origin_cad_m,
        )
        mesh = None
        if options.meshes:
            mesh = session.display_mesh(
                c.cad_id, axes=axes, origin_cad_m=origin_cad_m, grid_mm=options.mesh_mm
            )
        entries.append(ShapeEntry(c.name, shape, mesh))
        out.shapes.append(
            ShapeInfo(
                name=c.name,
                cells=len(shape.weights_m3),
                volume_m3=shape.volume_m3,
                csv_volume_m3=c.volume_m3,
                triangles=None if mesh is None else mesh.triangle_count,
                broken_columns=broken,
            )
        )
    stage(len(with_shape), len(with_shape), "Formas")
    out.shapes_bytes = shapes_file_bytes(
        entries,
        {
            "step": step_name or session.path.name,
            "sha256": session.sha256,
            "axes": axes.spec,
            "origin_m": list(origin_cad_m),
            "cell_mm": options.cell_mm,
            "mesh_grid_mm": options.mesh_mm if options.meshes else None,
        },
    )
    return out
