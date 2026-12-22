from __future__ import annotations

import json
from pathlib import Path

import pytest

from rovlab.cli import main, num


def test_num_uses_decimal_comma_and_avoids_negative_zero() -> None:
    assert num(1.256, 2) == "1,26"
    assert num(-0.0001, 2) == "0,00"
    assert num(0.5, 1, sign=True) == "+0,5"


def test_calc_report_on_example(example_csv: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["calc", str(example_csv), "--agua", "dulce"]) == 0
    out = capsys.readouterr().out
    assert "Flotabilidad neta" in out
    assert "Proa ARRIBA" in out  # el ejemplo ficticio tiene la popa caída
    assert "QUÉ MUEVE EL TRIMADO" in out


def test_calc_json(example_csv: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["calc", str(example_csv), "--rho", "998,2", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["engine_version"]
    assert data["attitude"]["bow_up_deg"] > 0
    assert len(data["input_hash"]) == 64


def test_calc_requires_water_density(example_csv: Path) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["calc", str(example_csv)])
    assert exc.value.code == 2


def test_calc_reports_import_errors(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "malo.csv"
    bad.write_text("nombre;tipo\nA;solido\n", encoding="utf-8")
    assert main(["calc", str(bad), "--agua", "mar"]) == 1
    assert "Faltan columnas obligatorias" in capsys.readouterr().err


def test_template_command(tmp_path: Path) -> None:
    dest = tmp_path / "componentes.csv"
    assert main(["plantilla", str(dest)]) == 0
    assert dest.exists()
    assert main(["plantilla", str(dest)]) == 1  # no sobrescribe sin --forzar
    assert main(["plantilla", str(dest), "--forzar"]) == 0


def test_calc_at_depth_uses_the_compression_column(
    example_csv: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = example_csv.read_text(encoding="utf-8-sig")
    lines = text.splitlines()
    lines[0] += ";compresion"
    lines = [
        line + (";1000:0,99; 3000:0,96" if line.startswith("Espuma sintáctica") else ";")
        if i
        else line
        for i, line in enumerate(lines)
    ]
    path = tmp_path / "con_curva.csv"
    path.write_text("\n".join(lines), encoding="utf-8")
    assert main(["calc", str(path), "--agua", "mar", "--json"]) == 0
    top = json.loads(capsys.readouterr().out)
    assert main(["calc", str(path), "--agua", "mar", "--json", "--profundidad", "2000"]) == 0
    deep = json.loads(capsys.readouterr().out)
    assert deep["net_buoyancy_kg"] < top["net_buoyancy_kg"]
    assert any(n["code"] == "at_depth" for n in deep["notices"])


def test_water_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["agua", "--salinidad", "35", "--temperatura", "15"]) == 0
    out = capsys.readouterr().out
    assert "1025,9" in out
    assert "TEOS-10" in out
    assert main(["agua", "--salinidad", "80", "--temperatura", "15"]) != 0
