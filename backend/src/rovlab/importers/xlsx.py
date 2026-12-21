"""Importar y exportar el formato de la plantilla en Excel (.xlsx) con openpyxl.

Se usan las mismas columnas que en el CSV. Los datos van en la hoja «Componentes»; si no
existe, se lee la primera hoja. En la exportación los números se escriben como números (no
como texto), para que se pueda operar con ellos en Excel.
"""

from __future__ import annotations

import io
from collections.abc import Iterator, Sequence
from datetime import date, datetime
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from rovlab.importers.csv_export import Cell, configuration_rows
from rovlab.importers.csv_import import ImportIssue, ImportResult, IssueLevel, import_rows
from rovlab.importers.template import TEMPLATE_HEADER, instruction_lines, template_examples
from rovlab.physics import RovConfiguration
from rovlab.units import parse_number

DATA_SHEET = "Componentes"
HELP_SHEET = "Instrucciones"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_ZIP_MAGIC = b"PK\x03\x04"


def looks_like_xlsx(raw: bytes) -> bool:
    """Un .xlsx es un ZIP: basta con mirar la firma, sin fiarse de la extensión."""
    return raw.startswith(_ZIP_MAGIC)


# --- importación --------------------------------------------------------------------------


def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "sí" if value else "no"
    if isinstance(value, int | float):
        # repr conserva todas las cifras; parse_number acepta punto y exponente
        return repr(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    return str(value).strip()


def _rows(sheet: Any, formulas: Any) -> Iterator[tuple[int, list[str]]]:
    """Filas como texto, numeradas como en Excel. `formulas` es la misma hoja leída sin
    valores calculados: si una fórmula no tiene valor guardado (el fichero no se ha abierto
    y guardado en Excel), se pasa la fórmula tal cual para que el importador la rechace."""
    raw = formulas.iter_rows(values_only=True)
    for number, cells in enumerate(sheet.iter_rows(values_only=True), start=1):
        texts = [_cell_text(v) for v in cells]
        raw_cells = next(raw, ())
        for i, (shown, source) in enumerate(zip(texts, raw_cells, strict=False)):
            if not shown and isinstance(source, str) and source.startswith("="):
                texts[i] = source
        yield number, texts


def import_xlsx_bytes(raw: bytes, *, name: str = "") -> ImportResult:
    try:
        book = load_workbook(io.BytesIO(raw), data_only=True, read_only=True)
        formulas_book = load_workbook(io.BytesIO(raw), data_only=False, read_only=True)
    except Exception as exc:  # openpyxl lanza tipos variados con ficheros dañados
        result = ImportResult(config=None)
        result.issues.append(ImportIssue(IssueLevel.ERROR, f"No se puede leer el Excel: {exc}"))
        return result
    try:
        sheet_name = DATA_SHEET if DATA_SHEET in book.sheetnames else book.sheetnames[0]
        result = import_rows(_rows(book[sheet_name], formulas_book[sheet_name]), name=name)
    finally:
        book.close()
        formulas_book.close()
    return result


# --- exportación --------------------------------------------------------------------------

_HEADER_FONT = Font(bold=True, color="FFFFFF")
_HEADER_FILL = PatternFill("solid", start_color="1F4E79")


def _write_table(sheet: Worksheet, rows: Sequence[dict[str, Cell]]) -> None:
    sheet.append(TEMPLATE_HEADER)
    for cell in sheet[1]:
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        cell.alignment = Alignment(horizontal="center", wrap_text=True)
    for row in rows:
        sheet.append([row.get(col) for col in TEMPLATE_HEADER])
    sheet.freeze_panes = "B2"
    for i, col in enumerate(TEMPLATE_HEADER, start=1):
        width = 34 if col in ("nombre", "notas") else max(11, min(len(col) + 2, 26))
        sheet.column_dimensions[get_column_letter(i)].width = width
    sheet.auto_filter.ref = sheet.dimensions


def _write_help(book: Workbook, extra: Sequence[str] = ()) -> None:
    sheet = book.create_sheet(HELP_SHEET)
    sheet.column_dimensions["A"].width = 130
    sheet.append(["ROV Engineering Lab: formato de la tabla de componentes"])
    sheet["A1"].font = Font(bold=True, size=13)
    for line in [*extra, *instruction_lines()]:
        sheet.append([line])
        sheet.cell(sheet.max_row, 1).alignment = Alignment(wrap_text=True, vertical="top")


def _to_bytes(book: Workbook) -> bytes:
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def configuration_xlsx_bytes(
    config: RovConfiguration,
    notes: Sequence[str] | None = None,
    *,
    load_notes: Sequence[str] = (),
    title: str = "",
) -> bytes:
    book = Workbook()
    sheet = book.active
    assert isinstance(sheet, Worksheet)
    sheet.title = DATA_SHEET
    _write_table(sheet, configuration_rows(config, notes, load_notes=load_notes))
    extra = [f"Configuración exportada: {title}"] if title else []
    _write_help(book, extra)
    return _to_bytes(book)


def _typed(value: str) -> Cell:
    """Los ejemplos de la plantilla están como texto («5,2»): en Excel van como números."""
    try:
        number = parse_number(value)
    except ValueError:
        return value
    return int(number) if number.is_integer() and "," not in value else number


def template_xlsx_bytes() -> bytes:
    book = Workbook()
    sheet = book.active
    assert isinstance(sheet, Worksheet)
    sheet.title = DATA_SHEET
    rows = [{k: _typed(v) for k, v in row.items()} for row in template_examples()]
    _write_table(sheet, rows)
    _write_help(book, ["Borra las filas de ejemplo y añade tus componentes."])
    return _to_bytes(book)
