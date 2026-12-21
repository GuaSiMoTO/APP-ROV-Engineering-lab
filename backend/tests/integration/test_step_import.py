# OCP es una extensión compilada sin stubs: pyright no ve sus símbolos.
# pyright: reportAttributeAccessIssue=false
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

R_OUT, R_IN, LENGTH, CAP = 50.0, 45.0, 200.0, 5.0  # mm


def _write_test_step(path: Path) -> None:
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Trsf, gp_Vec
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFDoc import XCAFDoc_DocumentTool

    doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())

    def named(label, name):  # type: ignore[no-untyped-def]
        TDataStd_Name.Set_s(label, TCollection_ExtendedString(name))
        return label

    def part(shape, name):  # type: ignore[no-untyped-def]
        return named(tool.AddShape(shape, False), name)

    def at(x: float, y: float, z: float):  # type: ignore[no-untyped-def]
        t = gp_Trsf()
        t.SetTranslation(gp_Vec(x, y, z))
        return TopLoc_Location(t)

    tube = BRepAlgoAPI_Cut(
        BRepPrimAPI_MakeCylinder(R_OUT, LENGTH).Shape(),
        BRepPrimAPI_MakeCylinder(R_IN, LENGTH).Shape(),
    ).Shape()
    cap = BRepPrimAPI_MakeCylinder(R_OUT, CAP).Shape()

    root = named(tool.NewShape(), "TestRov")
    pod = named(tool.NewShape(), "Carcasa")
    tool.AddComponent(pod, part(tube, "Tubo"), at(0, 0, 0))
    cap_label = part(cap, "Tapa")
    tool.AddComponent(pod, cap_label, at(0, 0, -CAP))
    tool.AddComponent(pod, cap_label, at(0, 0, LENGTH))
    tool.AddComponent(root, pod, at(0, 0, 0))
    tool.AddComponent(
        root, part(BRepPrimAPI_MakeBox(40, 40, 80).Shape(), "Bateria"), at(-20, -20, 60)
    )
    motor = part(BRepPrimAPI_MakeBox(10, 10, 10).Shape(), "Motor")
    tool.AddComponent(root, motor, at(100, 0, 0))
    tool.AddComponent(root, motor, at(-110, 0, 0))
    tool.AddComponent(
        root, part(BRepPrimAPI_MakeBox(100, 50, 20).Shape(), "Espuma"), at(-50, 60, 90)
    )
    # Bastidor en anillo alrededor de la carcasa: su centroide cae en el eje del tubo,
    # dentro de la envolvente, pero la pieza está fuera (caso real de DelanteraMedia).
    ring = BRepAlgoAPI_Cut(
        BRepPrimAPI_MakeCylinder(R_OUT + 20, 30).Shape(),
        BRepPrimAPI_MakeCylinder(R_OUT + 1, 30).Shape(),
    ).Shape()
    tool.AddComponent(root, part(ring, "Bastidor"), at(0, 0, 85))
    tool.UpdateAssemblies()

    writer = STEPCAFControl_Writer()
    writer.SetNameMode(True)
    writer.Transfer(doc, STEPControl_AsIs)
    writer.Write(str(path))


@pytest.fixture(scope="module")
def step_file(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("step") / "TestRov.step"
    _write_test_step(path)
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
