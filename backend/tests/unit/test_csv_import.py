from __future__ import annotations

from pathlib import Path

import pytest

from rovlab.importers.csv_import import import_csv, import_csv_text
from rovlab.importers.template import template_text, write_template
from rovlab.physics import DisplacementType, Source

HEADER = "nombre;tipo;masa [g];fuente_masa;volumen [L];fuente_volumen;cg_x [mm];cg_y [mm];cg_z [mm]"


def _errors(text: str) -> list[str]:
    return [str(i) for i in import_csv_text(text).errors]


def test_units_from_header_and_decimal_comma() -> None:
    result = import_csv_text(f"{HEADER}\nCámara;estanco;900;medido;0,6;solidworks;280;0;20\n")
    assert result.config is not None
    (c,) = result.config.components
    assert c.mass_kg == pytest.approx(0.9)
    assert c.volume_m3 == pytest.approx(0.0006)
    assert c.cg_m == pytest.approx((0.28, 0.0, 0.02))
    assert c.displacement_type is DisplacementType.WATERTIGHT
    assert c.mass_source is Source.MEASURED


def test_comma_delimiter_and_accented_headers() -> None:
    text = (
        "Nombre,Tipo,Masa [kg],Fuente masa,Volumen [m3],Fuente volumen,"
        "CG X [m],CG Y [m],CG Z [m],Categoría\n"
        "Bloque,espuma,1.0,medido,0.0025,medido,0,0,0.1,flotación\n"
    )
    result = import_csv_text(text)
    assert result.config is not None
    assert result.config.components[0].category == "flotación"


def test_dimensional_column_without_unit_is_rejected() -> None:
    text = "nombre;tipo;masa;fuente_masa;volumen [L];fuente_volumen;cg_x [mm];cg_y [mm];cg_z [mm]\n"
    errors = _errors(text + "a;solido;1;medido;1;medido;0;0;0\n")
    assert any("necesita unidad" in e for e in errors)


def test_wrong_unit_for_quantity_is_rejected() -> None:
    text = HEADER.replace("masa [g]", "masa [mm]") + "\n"
    assert any("no válida" in e for e in _errors(text))


def test_missing_source_is_an_error_with_line_number() -> None:
    errors = _errors(f"{HEADER}\nA;solido;100;;0,1;medido;0;0;0\n")
    assert errors and errors[0].startswith("línea 2")
    assert "fuente_masa" in errors[0]


def test_comments_and_empty_rows_are_skipped() -> None:
    text = f"{HEADER}\n# comentario;;;\n;;;;;;;;\nA;solido;100;medido;0,1;medido;0;0;0\n"
    result = import_csv_text(text)
    assert result.config is not None and len(result.config.components) == 1


def test_apparent_mass_gives_measured_volume() -> None:
    text = (
        "nombre;tipo;masa [kg];fuente_masa;masa_aparente_agua [kg];densidad_medicion [kg/m3];"
        "cg_x [mm];cg_y [mm];cg_z [mm]\n"
        "Espuma;espuma;2;medido;-3;1000;0;0;0\n"
    )
    result = import_csv_text(text)
    assert result.config is not None
    (c,) = result.config.components
    assert c.volume_m3 == pytest.approx(0.005)
    assert c.volume_source is Source.MEASURED


def test_external_load_row() -> None:
    text = (
        HEADER + ";fuerza_z [N]\n"
        "Pieza;solido;1000;medido;2;medido;0;0;0;\n"
        "Sumidero;carga_externa;;;;;100;0;0;-5\n"
    )
    result = import_csv_text(text)
    assert result.config is not None
    (load,) = result.config.external_loads
    assert load.force_z_n == pytest.approx(-5.0)
    assert load.point_m == pytest.approx((0.1, 0.0, 0.0))


def test_partial_cb_is_an_error() -> None:
    text = HEADER + ";cb_x [mm]\nA;estanco;100;medido;0,1;medido;0;0;0;5\n"
    assert any("CB incompleto" in e for e in _errors(text))


def test_quantity_must_be_integer() -> None:
    text = HEADER + ";cantidad\nA;solido;100;medido;0,1;medido;0;0;0;1,5\n"
    assert any("entero" in e for e in _errors(text))


def test_installed_column() -> None:
    text = HEADER + ";instalado\nA;solido;100;medido;0,1;medido;0;0;0;no\n"
    result = import_csv_text(text)
    assert result.config is not None and result.config.components[0].installed is False


def test_template_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "plantilla.csv"
    write_template(path)
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")  # BOM para Excel
    result = import_csv(path)
    assert not result.errors, [str(e) for e in result.errors]
    assert result.config is not None and len(result.config.components) == 3
    assert template_text().count("\r\n") >= 4


def test_cp1252_file_is_readable(tmp_path: Path) -> None:
    path = tmp_path / "excel.csv"
    path.write_bytes(f"{HEADER}\nBatería;estanco;3800;medido;2,2;medido;0;0;0\n".encode("cp1252"))
    result = import_csv(path)
    assert result.config is not None
    assert result.config.components[0].name == "Batería"
