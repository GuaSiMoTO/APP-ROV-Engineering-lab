"""STEP sintético -> lectura con OpenCascade -> reglas -> CSV -> cálculo.

Se omite si `cadquery-ocp` no está instalado (extra opcional `cad`).
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

pytest.importorskip("OCP")

from rovlab.cad.step_reader import StepSession
from rovlab.cli import main
from step_sample import CAP, LENGTH, R_IN, R_OUT, write_test_step


@pytest.fixture(scope="module")
def step_file(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("step") / "TestRov.step"
    write_test_step(path)
    return path


def test_reads_assembly_volumes_and_centroids(step_file: Path, tmp_path: Path) -> None:
    model = StepSession(step_file, cache_dir=tmp_path, progress=lambda _: None).model()
    ids = [c.id for c in model.components]
    assert ids == ["Carcasa", "Bateria", "Motor #1", "Motor #2", "Espuma", "Bastidor"]

    pod = model.component("Carcasa")
    assert pod.is_assembly
    assert sorted(p.path for p in pod.parts) == ["Carcasa/Tapa", "Carcasa/Tapa", "Carcasa/Tubo"]
    material = math.pi * (R_OUT**2 - R_IN**2) * LENGTH + 2 * math.pi * R_OUT**2 * CAP
    assert pod.volume_m3 == pytest.approx(material * 1e-9, rel=1e-6)
    assert pod.centroid_m == pytest.approx((0.0, 0.0, LENGTH / 2 * 1e-3), abs=1e-9)

    bat = model.component("Bateria")
    assert bat.volume_m3 == pytest.approx(40 * 40 * 80 * 1e-9)
    assert bat.centroid_m == pytest.approx((0.0, 0.0, 0.1))
    assert model.component("Motor #2").centroid_m == pytest.approx((-0.105, 0.005, 0.005))


def test_envelope_and_containment(step_file: Path, tmp_path: Path) -> None:
    session = StepSession(step_file, cache_dir=tmp_path, progress=lambda _: None)
    env = session.envelope("Carcasa", voxel_mm=1.0, closing_mm=3.0)
    exact = math.pi * R_OUT**2 * (LENGTH + 2 * CAP) * 1e-9
    assert env.volume_m3 == pytest.approx(exact, rel=0.05)
    assert env.centroid_m == pytest.approx((0.0, 0.0, LENGTH / 2 * 1e-3), abs=1e-3)
    assert env.contains == ("Bateria",)  # el bastidor que la rodea no cuenta como dentro


def test_cache_avoids_rereading(step_file: Path, tmp_path: Path) -> None:
    messages: list[str] = []
    StepSession(step_file, cache_dir=tmp_path, progress=messages.append).model()
    assert any("Leyendo" in m for m in messages)
    messages.clear()
    StepSession(step_file, cache_dir=tmp_path, progress=messages.append).model()
    assert any("caché" in m for m in messages)
    assert not any("Leyendo" in m for m in messages)


def test_cli_end_to_end(
    step_file: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("ROVLAB_CACHE_DIR", str(tmp_path / "cache"))
    template = tmp_path / "reglas_plantilla.csv"
    assert main(["reglas-step", str(step_file), str(template)]) == 0
    assert "Carcasa/Tubo" in template.read_text(encoding="utf-8-sig")

    rules = tmp_path / "reglas.csv"
    rules.write_text(
        "patron;tipo;volumen;masa [kg];densidad [kg/m3];fuente_masa\n"
        "Carcasa;estanco;envolvente;;1190;fabricante\n"
        "Bateria;estanco;;2,5;;medido\n"
        "Motor;inundado;;0,47;;medido\n"
        "Espuma;espuma;;;288;fabricante\n"
        "Bastidor;solido;;;1240;estimado\n",
        encoding="utf-8",
    )
    out = tmp_path / "componentes.csv"
    args = ["importar-step", str(step_file), "--reglas", str(rules), "--ejes", "z,x,y"]
    assert main([*args, "-o", str(out)]) == 0
    stdout = capsys.readouterr().out
    assert "Bateria" in stdout and "TOTAL" in stdout

    assert main(["calc", str(out), "--agua", "dulce"]) == 0
    report = capsys.readouterr().out
    assert "dentro de la envolvente" not in report  # las notas van al CSV, no al informe
    csv_text = out.read_text(encoding="utf-8-sig")
    assert "dentro de la envolvente de 'Carcasa'" in csv_text


def test_cli_reports_missing_rules(
    step_file: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("ROVLAB_CACHE_DIR", str(tmp_path / "cache"))
    rules = tmp_path / "reglas.csv"
    rules.write_text("patron;tipo;densidad [kg/m3]\nCarcasa;estanco;1190\n", encoding="utf-8")
    args = ["importar-step", str(step_file), "--reglas", str(rules), "--ejes", "z,x,y"]
    assert main([*args, "-o", str(tmp_path / "x.csv")]) == 1
    err = capsys.readouterr().err
    assert "'Bateria': ninguna regla" in err
    assert not (tmp_path / "x.csv").exists()
