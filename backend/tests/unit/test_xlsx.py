from __future__ import annotations

import io

import pytest
from openpyxl import Workbook, load_workbook

from helpers import EXAMPLES_DIR
from rovlab.importers.csv_import import import_csv, import_csv_text
from rovlab.importers.template import TEMPLATE_HEADER, template_text
from rovlab.importers.xlsx import (
    DATA_SHEET,
    configuration_xlsx_bytes,
    import_xlsx_bytes,
    looks_like_xlsx,
    template_xlsx_bytes,
)
from rovlab.physics.hashing import content_hash


def _book_bytes(rows: list[list[object]], sheet_title: str = "Hoja1") -> bytes:
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.title = sheet_title
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def test_round_trip_keeps_every_value() -> None:
    original = import_csv(EXAMPLES_DIR / "rov_ficticio_popa.csv")
    assert original.config is not None
    raw = configuration_xlsx_bytes(original.config, original.component_notes, title="R1")
    assert looks_like_xlsx(raw)
    back = import_xlsx_bytes(raw, name=original.config.name)
    assert not back.errors, back.issues
    assert back.config is not None
    assert content_hash(back.config) == content_hash(original.config)
    assert back.component_notes == original.component_notes


def test_numbers_are_written_as_numbers() -> None:
    original = import_csv(EXAMPLES_DIR / "rov_ficticio_popa.csv")
    assert original.config is not None
    book = load_workbook(io.BytesIO(configuration_xlsx_bytes(original.config)))
    sheet = book[DATA_SHEET]
    header = [c.value for c in sheet[1]]
    assert header == TEMPLATE_HEADER
    mass = sheet.cell(2, header.index("masa [kg]") + 1).value
    assert isinstance(mass, float)
    assert "Instrucciones" in book.sheetnames


def test_template_matches_the_csv_template() -> None:
    from_xlsx = import_xlsx_bytes(template_xlsx_bytes())
    from_csv = import_csv_text(template_text())
    assert not from_xlsx.errors and from_xlsx.config and from_csv.config
    assert content_hash(from_xlsx.config) == content_hash(from_csv.config)


def test_decimal_comma_text_and_spanish_booleans_are_accepted() -> None:
    raw = _book_bytes(
        [
            ["nombre", "tipo", "masa [g]", "fuente_masa", "volumen [L]", "fuente_volumen",
             "cg_x [mm]", "cg_y [mm]", "cg_z [mm]", "instalado"],
            ["Casco", "estanco", 5200, "medido", "6,5", "cad", 10, 0, -40, "sí"],
            ["Plomo", "lastre", "250", "medido", 0.022, "cad", -200, 0, -160, False],
        ]
    )  # fmt: skip
    result = import_xlsx_bytes(raw)
    assert not result.errors, result.issues
    assert result.config is not None
    casco, plomo = result.config.components
    assert casco.mass_kg == pytest.approx(5.2)
    assert casco.volume_m3 == pytest.approx(0.0065)
    assert plomo.mass_kg == pytest.approx(0.25) and not plomo.installed


def test_reads_the_components_sheet_even_if_it_is_not_the_first() -> None:
    book = Workbook()
    assert book.active is not None
    book.active.append(["cualquier cosa"])
    data = book.create_sheet(DATA_SHEET)
    data.append(["nombre", "tipo", "masa [kg]", "fuente_masa", "volumen [L]", "fuente_volumen",
                 "cg_x [mm]", "cg_y [mm]", "cg_z [mm]"])  # fmt: skip
    data.append(["Casco", "estanco", 5, "medido", 6, "cad", 0, 0, 0])
    buffer = io.BytesIO()
    book.save(buffer)
    result = import_xlsx_bytes(buffer.getvalue())
    assert not result.errors and result.config is not None
    assert result.config.components[0].name == "Casco"


def test_formula_without_cached_value_is_an_error_with_its_row() -> None:
    raw = _book_bytes(
        [
            ["nombre", "tipo", "masa [kg]", "fuente_masa", "volumen [L]", "fuente_volumen",
             "cg_x [mm]", "cg_y [mm]", "cg_z [mm]"],
            ["Casco", "estanco", "=2+3", "medido", 6, "cad", 0, 0, 0],
        ]
    )  # fmt: skip
    result = import_xlsx_bytes(raw)
    assert result.config is None
    assert any(i.line == 2 and "=2+3" in i.message for i in result.errors), result.issues


def test_corrupt_file_is_reported() -> None:
    result = import_xlsx_bytes(b"PK\x03\x04 esto no es un excel")
    assert result.config is None and result.errors
