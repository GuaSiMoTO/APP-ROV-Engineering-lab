"""Importación de una configuración desde CSV (Excel en español o internacional).

Formato:
- Cabeceras con la unidad entre corchetes en toda columna con dimensión: `masa [g]`,
  `volumen [L]`, `cg_x [mm]`... Sin unidad la columna se rechaza (nunca se supone).
- Separador `;`, `,` o tabulador (se detecta). Decimales con coma o punto.
- Las filas cuyo nombre empieza por `#` son comentarios.
- `tipo = carga_externa` define una fuerza vertical (`fuerza_z`, positiva hacia arriba)
  aplicada en el punto (cg_x, cg_y, cg_z).
"""

from __future__ import annotations

import csv
import io
import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from rovlab.physics import (
    Component,
    DisplacementType,
    ExternalLoad,
    InputError,
    RovConfiguration,
    Source,
    volume_from_apparent_mass,
)
from rovlab.physics.model import validate_compression
from rovlab.units import Quantity, UnitError, factor, parse_number


class IssueLevel(StrEnum):
    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True, slots=True)
class ImportIssue:
    level: IssueLevel
    message: str
    line: int | None = None

    def __str__(self) -> str:
        where = f"línea {self.line}: " if self.line is not None else ""
        return f"{where}{self.message}"


@dataclass(slots=True)
class ImportResult:
    config: RovConfiguration | None
    issues: list[ImportIssue] = field(default_factory=lambda: list[ImportIssue]())
    # Notas de cada componente, en el mismo orden que config.components.
    component_notes: list[str] = field(default_factory=lambda: list[str]())

    @property
    def errors(self) -> list[ImportIssue]:
        return [i for i in self.issues if i.level is IssueLevel.ERROR]

    @property
    def warnings(self) -> list[ImportIssue]:
        return [i for i in self.issues if i.level is IssueLevel.WARNING]


# Columnas admitidas: clave normalizada -> magnitud (None = texto).
COLUMNS: dict[str, Quantity | None] = {
    "nombre": None,
    "tipo": None,
    "cantidad": None,
    "masa": Quantity.MASS,
    "fuente_masa": None,
    "volumen": Quantity.VOLUME,
    "fuente_volumen": None,
    "masa_aparente_agua": Quantity.MASS,
    "densidad_medicion": Quantity.DENSITY,
    "densidad_material": Quantity.DENSITY,
    "cg_x": Quantity.LENGTH,
    "cg_y": Quantity.LENGTH,
    "cg_z": Quantity.LENGTH,
    "cb_x": Quantity.LENGTH,
    "cb_y": Quantity.LENGTH,
    "cb_z": Quantity.LENGTH,
    "fuente_posicion": None,
    "sigma_masa": Quantity.MASS,
    "sigma_volumen": Quantity.VOLUME,
    "sigma_posicion": Quantity.LENGTH,
    "fuerza_z": Quantity.FORCE,
    "instalado": None,
    "grupo": None,
    "categoria": None,
    "compresion": None,
    "notas": None,
}
REQUIRED_COLUMNS = ("nombre", "tipo", "masa", "fuente_masa", "cg_x", "cg_y", "cg_z")

EXTERNAL_LOAD = "carga_externa"
TYPE_VALUES: dict[str, DisplacementType | str] = {
    "solido": DisplacementType.SOLID,
    "estanco": DisplacementType.WATERTIGHT,
    "inundado": DisplacementType.FLOODED,
    "espuma": DisplacementType.FOAM,
    "lastre": DisplacementType.BALLAST,
    "cable": DisplacementType.CABLE,
    "aire_atrapado": DisplacementType.TRAPPED_AIR,
    EXTERNAL_LOAD: EXTERNAL_LOAD,
    **{t.value: t for t in DisplacementType},
}
SOURCE_VALUES: dict[str, Source] = {
    "medido": Source.MEASURED,
    "cad": Source.CAD,
    "solidworks": Source.SOLIDWORKS,
    "openscad": Source.OPENSCAD,
    "fabricante": Source.MANUFACTURER,
    "estimado": Source.ESTIMATED,
    **{s.value: s for s in Source},
}
TRUE_VALUES = {"si", "s", "1", "true", "x", "yes"}
FALSE_VALUES = {"no", "n", "0", "false"}

HEADER_RE = re.compile(r"^\s*(?P<name>[^\[]+?)\s*(?:\[(?P<unit>[^\]]*)\])?\s*$")


def normalize_token(text: str) -> str:
    """'Masa aparente-agua' -> 'masa_aparente_agua', sin tildes."""
    decomposed = unicodedata.normalize("NFKD", text)
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"[\s\-]+", "_", ascii_only.strip().lower())


@dataclass(frozen=True, slots=True)
class _Column:
    index: int
    key: str
    si_factor: float | None


class _RowError(Exception):
    pass


def decode_bytes(raw: bytes) -> str:
    """UTF-8 (con o sin BOM) o, si no lo es, Windows-1252 (CSV guardado por Excel)."""
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252")


def read_text(path: Path) -> str:
    return decode_bytes(path.read_bytes())


def detect_delimiter(text: str) -> str:
    first = next((line for line in text.splitlines() if line.strip()), "")
    return max((";", ",", "\t"), key=first.count)


def import_csv(path: Path) -> ImportResult:
    return import_csv_text(read_text(path), name=path.stem)


def import_csv_text(text: str, *, name: str = "") -> ImportResult:
    reader = csv.reader(io.StringIO(text), delimiter=detect_delimiter(text))
    # line_num se lee después de que el lector entregue la fila: es su línea en el fichero
    return import_rows(((reader.line_num, cells) for cells in reader), name=name)


def import_rows(rows: Iterable[tuple[int, Sequence[str]]], *, name: str = "") -> ImportResult:
    """Interpreta una tabla con el formato de la plantilla (primera fila = cabecera).

    `rows` da pares (número de línea o fila para los mensajes, celdas como texto). Lo usan
    el importador CSV y el de Excel.
    """
    result = ImportResult(config=None)
    iterator = iter(rows)
    first = next(iterator, None)
    if first is None:
        result.issues.append(ImportIssue(IssueLevel.ERROR, "El fichero está vacío"))
        return result

    columns = _parse_header(list(first[1]), result)
    if result.errors:
        return result

    components: list[Component] = []
    notes: list[str] = []
    loads: list[ExternalLoad] = []
    for line, cells in iterator:
        if not any(c.strip() for c in cells):
            continue
        values = {
            col.key: cells[col.index].strip() if col.index < len(cells) else ""
            for col in columns.values()
        }
        if values.get("nombre", "").startswith("#"):
            continue
        try:
            item = _parse_row(values, columns, result, line)
        except _RowError as exc:
            result.issues.append(ImportIssue(IssueLevel.ERROR, str(exc), line))
            continue
        except InputError as exc:
            result.issues.append(ImportIssue(IssueLevel.ERROR, str(exc), line))
            continue
        if isinstance(item, Component):
            components.append(item)
            notes.append(values.get("notas", ""))
        else:
            loads.append(item)

    if not components and not result.errors:
        result.issues.append(ImportIssue(IssueLevel.ERROR, "No hay ningún componente"))
    if not result.errors:
        result.config = RovConfiguration(tuple(components), tuple(loads), name=name)
        result.component_notes = notes
    return result


def _parse_header(header: list[str], result: ImportResult) -> dict[str, _Column]:
    columns: dict[str, _Column] = {}
    for index, raw in enumerate(header):
        if not raw.strip():
            continue
        match = HEADER_RE.match(raw)
        if match is None:
            result.issues.append(ImportIssue(IssueLevel.ERROR, f"Cabecera ilegible: '{raw}'", 1))
            continue
        key = normalize_token(match["name"])
        unit = match["unit"]
        if key not in COLUMNS:
            result.issues.append(
                ImportIssue(IssueLevel.WARNING, f"Columna desconocida '{raw}': se ignora", 1)
            )
            continue
        if key in columns:
            result.issues.append(ImportIssue(IssueLevel.ERROR, f"Columna repetida: '{raw}'", 1))
            continue
        quantity = COLUMNS[key]
        si_factor: float | None = None
        if quantity is not None:
            if not unit or not unit.strip():
                result.issues.append(
                    ImportIssue(
                        IssueLevel.ERROR,
                        f"La columna '{raw}' necesita unidad entre corchetes, "
                        f"p. ej. '{key} [...]' ({quantity.value})",
                        1,
                    )
                )
                continue
            try:
                si_factor = factor(quantity, unit)
            except UnitError as exc:
                result.issues.append(ImportIssue(IssueLevel.ERROR, f"'{raw}': {exc}", 1))
                continue
        columns[key] = _Column(index, key, si_factor)
    missing = [k for k in REQUIRED_COLUMNS if k not in columns]
    if missing:
        result.issues.append(
            ImportIssue(IssueLevel.ERROR, f"Faltan columnas obligatorias: {', '.join(missing)}", 1)
        )
    if (
        "volumen" not in columns
        and "masa_aparente_agua" not in columns
        and ("densidad_material" not in columns)
    ):
        result.issues.append(
            ImportIssue(
                IssueLevel.ERROR,
                "Hace falta una columna de volumen: 'volumen', 'masa_aparente_agua' "
                "(+ 'densidad_medicion') o 'densidad_material'",
                1,
            )
        )
    return columns


def _number(values: dict[str, str], columns: dict[str, _Column], key: str) -> float | None:
    text = values.get(key, "")
    if not text:
        return None
    try:
        value = parse_number(text)
    except ValueError as exc:
        raise _RowError(f"{key}: {exc}") from None
    si_factor = columns[key].si_factor
    return value * si_factor if si_factor is not None else value


def _required_number(values: dict[str, str], columns: dict[str, _Column], key: str) -> float:
    value = _number(values, columns, key)
    if value is None:
        raise _RowError(f"falta el valor de '{key}'")
    return value


def _source(values: dict[str, str], key: str, *, required: bool) -> Source | None:
    text = values.get(key, "")
    if not text:
        if required:
            raise _RowError(
                f"falta '{key}' (medido, cad, solidworks, openscad, fabricante, estimado)"
            )
        return None
    source = SOURCE_VALUES.get(normalize_token(text))
    if source is None:
        raise _RowError(
            f"{key} '{text}' no válida (medido, cad, solidworks, openscad, fabricante, estimado)"
        )
    return source


def _point(
    values: dict[str, str], columns: dict[str, _Column], prefix: str
) -> tuple[float, float, float] | None:
    coords = [_number(values, columns, f"{prefix}_{axis}") for axis in "xyz"]
    if all(c is None for c in coords):
        return None
    if any(c is None for c in coords):
        raise _RowError(f"{prefix.upper()} incompleto: indica x, y y z o deja las tres vacías")
    x, y, z = coords
    assert x is not None and y is not None and z is not None
    return (x, y, z)


def _parse_row(
    values: dict[str, str],
    columns: dict[str, _Column],
    result: ImportResult,
    line: int,
) -> Component | ExternalLoad:
    name = values.get("nombre", "")
    if not name:
        raise _RowError("falta el nombre")
    type_text = values.get("tipo", "")
    kind = TYPE_VALUES.get(normalize_token(type_text))
    if kind is None:
        valid = "solido, estanco, inundado, espuma, lastre, cable, aire_atrapado, carga_externa"
        raise _RowError(f"tipo '{type_text}' no válido ({valid})")

    point = _point(values, columns, "cg")
    if point is None:
        raise _RowError("falta la posición (cg_x, cg_y, cg_z)")

    if kind == EXTERNAL_LOAD:
        if "fuerza_z" not in columns:
            raise _RowError("las cargas externas necesitan la columna 'fuerza_z [N]'")
        ignored = [k for k in ("masa", "volumen", "cantidad") if values.get(k)]
        if ignored:
            result.issues.append(
                ImportIssue(
                    IssueLevel.WARNING,
                    f"'{name}' es una carga externa: se ignoran {', '.join(ignored)}",
                    line,
                )
            )
        return ExternalLoad(
            name=name,
            force_z_n=_required_number(values, columns, "fuerza_z"),
            point_m=point,
            source=_source(values, "fuente_posicion", required=False),
        )

    assert isinstance(kind, DisplacementType)
    mass = _required_number(values, columns, "masa")
    mass_source = _source(values, "fuente_masa", required=True)
    assert mass_source is not None
    volume, volume_source = _resolve_volume(values, columns, mass, name, result, line)

    quantity_value = _number(values, columns, "cantidad")
    quantity = 1
    if quantity_value is not None:
        if quantity_value != int(quantity_value) or quantity_value < 1:
            raise _RowError(f"cantidad debe ser un entero ≥ 1 (recibido {quantity_value:g})")
        quantity = int(quantity_value)

    installed_text = normalize_token(values.get("instalado", ""))
    if not installed_text or installed_text in TRUE_VALUES:
        installed = True
    elif installed_text in FALSE_VALUES:
        installed = False
    else:
        raise _RowError(f"instalado '{values['instalado']}' no válido (sí/no)")

    return Component(
        name=name,
        mass_kg=mass,
        volume_m3=volume,
        cg_m=point,
        cb_m=_point(values, columns, "cb"),
        displacement_type=kind,
        mass_source=mass_source,
        volume_source=volume_source,
        quantity=quantity,
        installed=installed,
        group=values.get("grupo", ""),
        category=values.get("categoria", ""),
        position_source=_source(values, "fuente_posicion", required=False),
        mass_sigma_kg=_number(values, columns, "sigma_masa"),
        volume_sigma_m3=_number(values, columns, "sigma_volumen"),
        position_sigma_m=_number(values, columns, "sigma_posicion"),
        compression=parse_compression(values.get("compresion", "")),
    )


_CURVE_POINT_RE = re.compile(r"^\s*([-+0-9.,]+)\s*m?\s*:\s*([-+0-9.,]+)\s*$")


def parse_compression(text: str) -> tuple[tuple[float, float], ...] | None:
    """«1000:0,99; 3000:0,96» (profundidad en m : fracción de volumen) o vacío."""
    if not text.strip():
        return None
    points: list[tuple[float, float]] = []
    for part in re.split(r"[;|]", text):
        if not part.strip():
            continue
        match = _CURVE_POINT_RE.match(part)
        if match is None:
            raise _RowError(
                f"compresión '{part.strip()}' no válida: usa «profundidad:fracción», "
                "por ejemplo «1000:0,99; 3000:0,96»"
            )
        try:
            depth, ratio = (float(g.replace(",", ".")) for g in match.groups())
        except ValueError as exc:
            raise _RowError(f"compresión '{part.strip()}' no válida") from exc
        points.append((depth, ratio))
    try:
        validate_compression(tuple(points), "compresión")
    except InputError as exc:
        raise _RowError(str(exc)) from exc
    return tuple(points)


def _resolve_volume(
    values: dict[str, str],
    columns: dict[str, _Column],
    mass: float,
    name: str,
    result: ImportResult,
    line: int,
) -> tuple[float, Source]:
    """Volumen directo, por pesada sumergida o por densidad del material (en ese orden)."""
    volume = _number(values, columns, "volumen")
    apparent = _number(values, columns, "masa_aparente_agua")
    material_density = _number(values, columns, "densidad_material")
    given_source = _source(values, "fuente_volumen", required=False)

    if volume is not None:
        if apparent is not None or material_density is not None:
            result.issues.append(
                ImportIssue(
                    IssueLevel.WARNING,
                    f"'{name}': hay volumen directo; se ignoran masa aparente y densidad",
                    line,
                )
            )
        if given_source is None:
            raise _RowError("falta 'fuente_volumen'")
        return volume, given_source

    if apparent is not None:
        density = _number(values, columns, "densidad_medicion")
        if density is None:
            raise _RowError("con 'masa_aparente_agua' hace falta 'densidad_medicion'")
        return (
            volume_from_apparent_mass(mass, apparent, density),
            given_source or Source.MEASURED,
        )

    if material_density is not None:
        if material_density <= 0:
            raise _RowError("densidad_material debe ser positiva")
        result.issues.append(
            ImportIssue(
                IssueLevel.WARNING,
                f"'{name}': volumen calculado como masa / densidad del material",
                line,
            )
        )
        return mass / material_density, given_source or Source.ESTIMATED

    raise _RowError("falta el volumen (volumen, masa_aparente_agua o densidad_material)")
