from __future__ import annotations

from pathlib import Path

from rovlab.physics import Component, DisplacementType, Source, Vec3

EXAMPLES_DIR = Path(__file__).resolve().parents[1] / "examples"


def make_component(
    name: str = "pieza",
    *,
    mass_kg: float = 1.0,
    volume_m3: float = 0.001,
    cg: Vec3 = (0.0, 0.0, 0.0),
    cb: Vec3 | None = None,
    kind: DisplacementType = DisplacementType.SOLID,
    quantity: int = 1,
    installed: bool = True,
    mass_source: Source = Source.MEASURED,
    volume_source: Source = Source.MEASURED,
    position_source: Source | None = None,
    mass_sigma_kg: float | None = None,
    volume_sigma_m3: float | None = None,
    position_sigma_m: float | None = None,
) -> Component:
    return Component(
        name=name,
        mass_kg=mass_kg,
        volume_m3=volume_m3,
        cg_m=cg,
        cb_m=cb,
        displacement_type=kind,
        mass_source=mass_source,
        volume_source=volume_source,
        quantity=quantity,
        installed=installed,
        position_source=position_source,
        mass_sigma_kg=mass_sigma_kg,
        volume_sigma_m3=volume_sigma_m3,
        position_sigma_m=position_sigma_m,
    )
