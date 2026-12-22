"""Formas por celdas a partir de mallas (sin OpenCascade)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from rovlab.cad.frames import parse_axes
from rovlab.cad.shapes import envelope_occupancy, occupancy_to_shape, solid_occupancy
from rovlab.cad.voxel import envelope_from_triangles

# Caja unidad con las caras hacia fuera (dos triángulos por cara, sentido antihorario).
_V = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], dtype=float)
_FACES = [
    (0, 2, 3, 1),  # x = 0
    (4, 5, 7, 6),  # x = 1
    (0, 1, 5, 4),  # y = 0
    (2, 6, 7, 3),  # y = 1
    (0, 4, 6, 2),  # z = 0
    (1, 3, 7, 5),  # z = 1
]


def box(size=(10.0, 20.0, 30.0), at=(0.0, 0.0, 0.0), inward: bool = False) -> np.ndarray:
    tris = []
    for a, b, c, d in _FACES:
        tris += [(a, b, c), (a, c, d)]
    out = _V[np.array(tris)] * np.array(size) + np.array(at)
    return out[:, ::-1] if inward else out


def test_box_volume_is_exact_on_the_grid() -> None:
    tris = box((10.0, 20.0, 30.0), at=(0.3, 0.7, 0.1))
    volume = np.abs(np.einsum("ij,ij->i", tris[:, 0], np.cross(tris[:, 1], tris[:, 2]))).sum()
    assert volume > 0
    _, frac, broken = solid_occupancy(tris, cell=2.0)
    assert broken == 0
    assert frac.sum() * 8.0 == pytest.approx(6000.0, rel=0.03)


def test_cavity_is_not_filled_and_orientation_does_not_matter() -> None:
    outer = box((40.0, 40.0, 40.0))
    inner = box((20.0, 20.0, 20.0), at=(10.0, 10.0, 10.0), inward=True)
    _, frac, _ = solid_occupancy(np.concatenate([outer, inner]), cell=2.0)
    assert frac.sum() * 8.0 == pytest.approx(64000 - 8000, rel=0.03)
    # Malla entera al revés: sigue contando como sólido.
    _, flipped, _ = solid_occupancy(box((40.0, 40.0, 40.0), inward=True), cell=2.0)
    assert flipped.sum() * 8.0 == pytest.approx(64000, rel=0.03)


def test_open_mesh_columns_are_dropped() -> None:
    tris = box((20.0, 20.0, 20.0))[:-2]  # sin la tapa de arriba
    _, frac, broken = solid_occupancy(tris, cell=2.0)
    assert broken > 0 and frac.sum() == 0


def test_shape_goes_to_rov_frame_in_metres() -> None:
    tris = box((10.0, 20.0, 30.0), at=(100.0, 0.0, 0.0))  # mm, CAD
    origin, frac, _ = solid_occupancy(tris, cell=2.0)
    shape = occupancy_to_shape(origin, 2.0, frac, parse_axes("z,x,y"), (0.0, 0.0, 0.0))
    cx, cy, cz = shape.centroid_m
    # ROV X = CAD z (15 mm), Y = CAD x (105 mm), Z = CAD y (10 mm)
    assert (cx, cy, cz) == pytest.approx((0.015, 0.105, 0.010), abs=5e-4)
    assert shape.volume_m3 == pytest.approx(6e-6, rel=0.03)
    assert shape.cell_m == pytest.approx(0.002)


def test_envelope_is_grouped_into_cells() -> None:
    solid = envelope_from_triangles(box((40.0, 40.0, 40.0)), voxel=1.0, closing=3.0)
    _, cell, frac = envelope_occupancy(solid, 4.0)
    assert cell == 4.0
    assert frac.sum() * 64 == pytest.approx(solid.volume, rel=1e-9)


# --- fichero .rovformas y CLI -------------------------------------------------------------------


def _cube_shape(side: float = 0.1, cell: float = 0.01):
    from rovlab.physics.surface import Shape

    axis = np.arange(-side / 2 + cell / 2, side / 2, cell)
    grid = np.stack(np.meshgrid(axis, axis, axis, indexing="ij"), axis=-1).reshape(-1, 3)
    return Shape(grid, np.full(len(grid), cell**3), cell)


def test_shapes_file_roundtrip_and_validation() -> None:
    import io
    import json
    import zipfile

    from rovlab.importers.shapes_file import ShapeEntry, read_shapes_file, shapes_file_bytes
    from rovlab.physics import InputError

    data = shapes_file_bytes([ShapeEntry("Casco", _cube_shape())], {"step": "x.step"})
    entries, source = read_shapes_file(data)
    assert [e.name for e in entries] == ["Casco"] and source == {"step": "x.step"}
    assert entries[0].shape.volume_m3 == pytest.approx(0.001, rel=1e-6)

    def rewrite(manifest: dict) -> bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(buffer, "w") as dst:
            for name in src.namelist():
                if name != "manifest.json":
                    dst.writestr(name, src.read(name))
            dst.writestr("manifest.json", json.dumps(manifest))
        return buffer.getvalue()

    manifest = json.loads(zipfile.ZipFile(io.BytesIO(data)).read("manifest.json"))
    twice = {**manifest, "components": manifest["components"] * 2}
    with pytest.raises(InputError, match="dos veces"):
        read_shapes_file(rewrite(twice))
    with pytest.raises(InputError, match="Falta la forma"):
        read_shapes_file(rewrite({**manifest, "components": [{"name": "X", "file": "no.forma"}]}))
    with pytest.raises(InputError):
        read_shapes_file(rewrite({**manifest, "format": "otro"}))


def test_calc_with_shapes_prints_surface(
    example_csv: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from rovlab.cli import main
    from rovlab.importers.csv_import import decode_bytes, import_csv_text
    from rovlab.importers.shapes_file import ShapeEntry, write_shapes_file

    config = import_csv_text(decode_bytes(example_csv.read_bytes())).config
    assert config is not None
    entries = [
        ShapeEntry(c.name, _cube_shape(c.volume_m3 ** (1 / 3) + 0.01))
        for c in config.components
        if c.volume_m3 > 0
    ]
    shapes = tmp_path / "formas.rovformas"
    write_shapes_file(shapes, entries, {})
    assert main(["calc", str(example_csv), "--agua", "dulce", "--formas", str(shapes)]) == 0
    out = capsys.readouterr().out
    assert "FLOTANDO EN SUPERFICIE" in out and "GM transversal" in out
    assert (
        main(["calc", str(example_csv), "--agua", "dulce", "--formas", str(shapes), "--json"]) == 0
    )
    assert '"surface"' in capsys.readouterr().out
