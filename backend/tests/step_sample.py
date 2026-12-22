# OCP es una extensión compilada sin stubs: pyright no ve sus símbolos.
# pyright: reportAttributeAccessIssue=false
"""STEP sintético para las pruebas: una carcasa estanca (tubo y dos tapas) con la batería
dentro, dos motores, una espuma y un bastidor en anillo alrededor de la carcasa.

Necesita `cadquery-ocp` (extra `cad`): las pruebas que lo usan se omiten sin él.
"""

from __future__ import annotations

from pathlib import Path

R_OUT, R_IN, LENGTH, CAP = 50.0, 45.0, 200.0, 5.0  # mm


def write_test_step(path: Path) -> None:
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
