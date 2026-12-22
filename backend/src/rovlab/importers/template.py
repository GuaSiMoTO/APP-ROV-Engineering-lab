"""Plantilla CSV para introducir componentes (abre bien en Excel en español)."""

from __future__ import annotations

import csv
import io
from pathlib import Path

TEMPLATE_HEADER = [
    "nombre",
    "grupo",
    "tipo",
    "cantidad",
    "masa [kg]",
    "fuente_masa",
    "volumen [L]",
    "fuente_volumen",
    "masa_aparente_agua [kg]",
    "densidad_medicion [kg/m3]",
    "densidad_material [kg/m3]",
    "cg_x [mm]",
    "cg_y [mm]",
    "cg_z [mm]",
    "cb_x [mm]",
    "cb_y [mm]",
    "cb_z [mm]",
    "fuente_posicion",
    "sigma_masa [kg]",
    "sigma_volumen [L]",
    "sigma_posicion [mm]",
    "fuerza_z [N]",
    "compresion",
    "instalado",
    "notas",
]

_INSTRUCTIONS = [
    "# Ejes del ROV: X hacia proa, Y hacia babor, Z hacia arriba. "
    "Las unidades van entre corchetes y se pueden cambiar (g, kg / L, m3, cm3 / mm, m).",
    "# tipo: solido, estanco, inundado, espuma, lastre, cable, aire_atrapado, carga_externa. "
    "fuentes: medido, cad, solidworks, openscad, fabricante, estimado.",
    "# Volumen: rellena 'volumen', o bien 'masa_aparente_agua' + 'densidad_medicion' "
    "(pesada sumergida), o 'densidad_material'. cb_* solo si difiere del CG (carcasas, espuma).",
    "# compresion (opcional, espumas): profundidad en m y fracción del volumen en superficie, "
    "p. ej. 1000:0,99; 3000:0,96.",
    "# Las filas que empiezan por # se ignoran. Borra los ejemplos y añade tus componentes.",
]

_EXAMPLES: list[dict[str, str]] = [
    {
        "nombre": "EJEMPLO Carcasa electrónica",
        "grupo": "electrónica",
        "tipo": "estanco",
        "cantidad": "1",
        "masa [kg]": "5,2",
        "fuente_masa": "medido",
        "volumen [L]": "6,0",
        "fuente_volumen": "solidworks",
        "cg_x [mm]": "50",
        "cg_y [mm]": "0",
        "cg_z [mm]": "-40",
        "cb_x [mm]": "50",
        "cb_y [mm]": "0",
        "cb_z [mm]": "0",
        "fuente_posicion": "solidworks",
        "instalado": "sí",
    },
    {
        "nombre": "EJEMPLO Bloque de espuma",
        "grupo": "flotación",
        "tipo": "espuma",
        "cantidad": "1",
        "masa [kg]": "2,1",
        "fuente_masa": "medido",
        "masa_aparente_agua [kg]": "-3,1",
        "densidad_medicion [kg/m3]": "1000",
        "cg_x [mm]": "0",
        "cg_y [mm]": "0",
        "cg_z [mm]": "180",
        "fuente_posicion": "medido",
        "instalado": "sí",
    },
    {
        "nombre": "EJEMPLO Plomo",
        "grupo": "lastre",
        "tipo": "lastre",
        "cantidad": "2",
        "masa [kg]": "0,25",
        "fuente_masa": "medido",
        "densidad_material [kg/m3]": "11340",
        "fuente_volumen": "fabricante",
        "cg_x [mm]": "-200",
        "cg_y [mm]": "0",
        "cg_z [mm]": "-160",
        "fuente_posicion": "medido",
        "instalado": "sí",
    },
]


def instruction_lines() -> list[str]:
    """Instrucciones de la plantilla, sin el «#» de comentario del CSV."""
    return [line.removeprefix("#").strip() for line in _INSTRUCTIONS]


def template_examples() -> list[dict[str, str]]:
    return [dict(row) for row in _EXAMPLES]


def template_text() -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(TEMPLATE_HEADER)
    for line in _INSTRUCTIONS:
        writer.writerow([line])
    for row in _EXAMPLES:
        writer.writerow([row.get(col, "") for col in TEMPLATE_HEADER])
    return buffer.getvalue()


def write_template(path: Path) -> None:
    # utf-8 con BOM para que Excel en Windows muestre bien las tildes.
    path.write_text(template_text(), encoding="utf-8-sig", newline="")
