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
