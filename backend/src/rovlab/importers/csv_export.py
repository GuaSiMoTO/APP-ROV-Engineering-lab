"""Exportación de una configuración al CSV de la plantilla (ida y vuelta con `import_csv_text`)."""

from __future__ import annotations

import csv
import io
from collections.abc import Sequence
from decimal import Decimal

from rovlab.importers.step_rules import SOURCE_LABEL_ES, TYPE_LABEL_ES
from rovlab.importers.template import TEMPLATE_HEADER
from rovlab.physics import RovConfiguration, Source, Vec3


def fmt(value: float | None, decimals: int | None = None) -> str:
    """Número con coma decimal, sin exponente ni ceros sobrantes: 0,25 · 12 · -3,5.

    Sin `decimals` se escriben todas las cifras necesarias para recuperar el valor.
    """
    if value is None:
        return ""
    text = format(Decimal(repr(value)), "f") if decimals is None else f"{value:.{decimals}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in ("-0", ""):
        text = "0"
    return text.replace(".", ",")


def _source(source: Source | None) -> str:
    return SOURCE_LABEL_ES[source] if source is not None else ""


def _point(prefix: str, point: Vec3 | None) -> dict[str, str]:
    if point is None:
        return {}
    return {f"{prefix}_{axis} [mm]": fmt(v * 1000) for axis, v in zip("xyz", point, strict=True)}


def configuration_csv_text(
    config: RovConfiguration, notes: Sequence[str] | None = None, *, load_notes: Sequence[str] = ()
) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(TEMPLATE_HEADER)
    for i, c in enumerate(config.components):
        row = {
            "nombre": c.name,
            "grupo": c.group,
            "tipo": TYPE_LABEL_ES[c.displacement_type],
            "cantidad": str(c.quantity),
            "masa [kg]": fmt(c.mass_kg),
            "fuente_masa": _source(c.mass_source),
            "volumen [L]": fmt(c.volume_m3 * 1000),
            "fuente_volumen": _source(c.volume_source),
            **_point("cg", c.cg_m),
            **_point("cb", c.cb_m),
            "fuente_posicion": _source(c.position_source),
            "sigma_masa [kg]": fmt(c.mass_sigma_kg),
            "sigma_volumen [L]": fmt(
                None if c.volume_sigma_m3 is None else c.volume_sigma_m3 * 1000
            ),
            "sigma_posicion [mm]": fmt(
                None if c.position_sigma_m is None else c.position_sigma_m * 1000
            ),
            "instalado": "sí" if c.installed else "no",
            "notas": notes[i] if notes is not None and i < len(notes) else "",
        }
        writer.writerow([row.get(col, "") for col in TEMPLATE_HEADER])
    for i, load in enumerate(config.external_loads):
        row = {
            "nombre": load.name,
            "tipo": "carga_externa",
            **_point("cg", load.point_m),
            "fuente_posicion": _source(load.source),
            "fuerza_z [N]": fmt(load.force_z_n),
            "notas": load_notes[i] if i < len(load_notes) else "",
        }
        writer.writerow([row.get(col, "") for col in TEMPLATE_HEADER])
    return buffer.getvalue()
