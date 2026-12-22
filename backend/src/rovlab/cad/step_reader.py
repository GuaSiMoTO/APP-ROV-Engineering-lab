# OCP es una extensión compilada sin stubs: pyright no ve sus símbolos.
# pyright: reportAttributeAccessIssue=false
"""Lectura de STEP con OpenCascade (paquete opcional `cadquery-ocp`).

Extrae, para cada ocurrencia de primer nivel del ensamblaje, las piezas con su volumen y
centroide en coordenadas del ensamblaje, y calcula envolventes por voxelización. Los
resultados se guardan en caché (clave: SHA-256 del fichero + parámetros), porque leer un
STEP grande tarda minutos.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from rovlab.cad.frames import AxesMap
from rovlab.cad.mesh import DEFAULT_CAD_GRID_M, Mesh, cad_mesh, mesh_from_bytes, mesh_to_bytes
from rovlab.cad.model import (
    EXTRACTOR_VERSION,
    CadComponent,
    CadModel,
    CadPart,
    Envelope,
    clean_name,
    envelope_from_dict,
    envelope_to_dict,
    model_from_dict,
    model_to_dict,
    unique_ids,
)
from rovlab.cad.shapes import envelope_occupancy, occupancy_to_shape, solid_occupancy
from rovlab.cad.voxel import envelope_from_triangles
from rovlab.physics.model import Vec3
from rovlab.physics.surface import Shape, shape_from_bytes, shape_to_bytes

MM = 1e-3
MM3 = 1e-9

Progress = Callable[[str], None]


class StepError(RuntimeError):
    pass


ENVELOPE_VERSION = "2"  # cambia si cambia el cálculo de envolventes o de contención
SHAPE_VERSION = "1"  # cambia si cambia el cálculo de las formas
MESH_VERSION = "1"  # cambia si cambia la malla del visor
# Mallado para el visor: 1 mm de flecha y 0,5 rad entre normales (los cilindros pequeños,
# como tornillos, salen con pocos lados; con 0,2 rad el 10inchRov pasaba de 2,6 M triángulos).
DISPLAY_DEFLECTION_MM = 1.0
DISPLAY_ANGLE_RAD = 0.5
CONTAINED_FRACTION = 0.9


def _stderr(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def default_cache_dir() -> Path:
    if env := os.environ.get("ROVLAB_CACHE_DIR"):
        return Path(env)
    base = os.environ.get("LOCALAPPDATA")
    return (Path(base) if base else Path.home() / ".cache") / "rovlab" / "cache" / "step"


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _ocp() -> Any:
    try:
        import OCP
    except ImportError as exc:  # pragma: no cover - depende de la instalación
        raise StepError(
            "Leer STEP requiere OpenCascade: instala el extra 'cad' (pip install -e \".[cad]\")"
        ) from exc
    return OCP


class StepSession:
    """Acceso perezoso a un STEP: usa la caché y solo lee el fichero si hace falta."""

    def __init__(
        self,
        path: Path,
        *,
        cache_dir: Path | None = None,
        use_cache: bool = True,
        progress: Progress = _stderr,
        sha256: str | None = None,
    ) -> None:
        """`sha256`: la huella del fichero si ya se conoce (evita leerlo entero otra vez)."""
        self.path = path
        self.cache_dir = cache_dir or default_cache_dir()
        self.use_cache = use_cache
        self.progress = progress
        self._sha: str | None = sha256
        self._model: CadModel | None = None
        self._shapes: dict[str, list[Any]] | None = None  # id -> TopoDS_Shape (mm)

    # --- caché ----------------------------------------------------------------------

    @property
    def sha256(self) -> str:
        if self._sha is None:
            self._sha = file_sha256(self.path)
        return self._sha

    def _cache_file(self, *key: str) -> Path:
        digest = hashlib.sha256("|".join((EXTRACTOR_VERSION, *key)).encode()).hexdigest()[:24]
        return self.cache_dir / f"{self.sha256[:16]}_{digest}.json"

    def _load_json(self, path: Path) -> dict[str, Any] | None:
        if not self.use_cache or not path.is_file():
            return None
        try:
            data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if data.get("extractor_version") == EXTRACTOR_VERSION else None

    def _save_json(self, path: Path, data: dict[str, Any]) -> None:
        if not self.use_cache:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    # --- modelo ---------------------------------------------------------------------

    def model(self) -> CadModel:
        if self._model is not None:
            return self._model
        cache = self._cache_file("model")
        data = self._load_json(cache)
        if data is not None and data.get("sha256") == self.sha256:
            self.progress(f"Usando caché de {self.path.name}")
            self._model = model_from_dict(data)
            return self._model
        self._read()
        assert self._model is not None
        self._save_json(cache, model_to_dict(self._model))
        return self._model

    def cached_envelope(
        self, component_id: str, *, voxel_mm: float, closing_mm: float
    ) -> Envelope | None:
        """La envolvente si ya está calculada (en la caché); no lee el STEP."""
        data = self._load_json(self._envelope_cache(component_id, voxel_mm, closing_mm))
        return None if data is None else envelope_from_dict(data)

    def _envelope_cache(self, component_id: str, voxel_mm: float, closing_mm: float) -> Path:
        return self._cache_file(
            "envelope", ENVELOPE_VERSION, component_id, f"{voxel_mm:g}", f"{closing_mm:g}"
        )

    def envelope(self, component_id: str, *, voxel_mm: float, closing_mm: float) -> Envelope:
        model = self.model()
        component = model.component(component_id)
        cache = self._envelope_cache(component_id, voxel_mm, closing_mm)
        data = self._load_json(cache)
        if data is not None:
            return envelope_from_dict(data)
        if self._shapes is None:
            self._read()
        assert self._shapes is not None
        self.progress(f"Calculando envolvente de '{component.id}' (voxel {voxel_mm:g} mm)...")
        t0 = time.perf_counter()
        triangles = _triangulate(self._shapes[component_id], deflection=voxel_mm / 4)
        solid = envelope_from_triangles(triangles, voxel=voxel_mm, closing=closing_mm)
        # Un componente está dentro si al menos CONTAINED_FRACTION de su superficie lo está.
        # El centroide solo sirve de filtro previo: el de un bastidor que rodea la carcasa
        # cae dentro de ella aunque la pieza esté fuera.
        inside_ids: list[str] = []
        for other in model.components:
            if other.id == component_id or other.volume_m3 <= 0:
                continue
            if not solid.contains(tuple(x / MM for x in other.centroid_m)):  # type: ignore[arg-type]
                continue
            surface = _triangulate(self._shapes[other.id], deflection=max(voxel_mm, 0.5))
            fraction = solid.surface_fraction_inside(surface)
            if fraction >= CONTAINED_FRACTION:
                inside_ids.append(other.id)
            else:
                self.progress(
                    f"  '{other.id}' tiene el centroide dentro, pero solo el {fraction:.0%} "
                    "de su superficie: se considera fuera"
                )
        inside = tuple(inside_ids)
        cx, cy, cz = solid.centroid
        env = Envelope(
            component_id=component_id,
            volume_m3=solid.volume * MM3,
            centroid_m=(cx * MM, cy * MM, cz * MM),
            voxel_m=voxel_mm * MM,
            closing_m=closing_mm * MM,
            contains=inside,
        )
        self.progress(
            f"  {env.volume_m3 * 1000:.3f} L en {time.perf_counter() - t0:.0f} s"
            + (f"; contiene: {', '.join(inside)}" if inside else "")
        )
        self._save_json(cache, envelope_to_dict(env))
        return env

    def shape(
        self,
        component_id: str,
        *,
        part_paths: tuple[str, ...] | None,
        envelope: bool,
        cell_mm: float,
        voxel_mm: float,
        closing_mm: float,
        axes: AxesMap,
        origin_cad_m: Vec3,
    ) -> tuple[Shape, int]:
        """Forma del componente en el marco del ROV y columnas descartadas (malla abierta).

        Con `envelope` usa la envolvente (voxel y cierre como en `envelope`); si no, el
        material de las piezas `part_paths` (todas si es None).
        """
        model = self.model()
        component = model.component(component_id)
        key = (
            "shape",
            SHAPE_VERSION,
            component_id,
            "envelope" if envelope else "|".join(part_paths or ("*",)),
            f"{cell_mm:g}",
            f"{voxel_mm:g}" if envelope else "",
            f"{closing_mm:g}" if envelope else "",
            axes.spec,
            ",".join(f"{v:.9g}" for v in origin_cad_m),
        )
        cache = self._cache_file(*key).with_suffix(".shape")
        if self.use_cache and cache.is_file():
            try:
                data = cache.read_bytes()
                broken = int(data[:12].decode().strip() or 0)
                return shape_from_bytes(data[12:]), broken
            except (OSError, ValueError):
                pass
        if self._shapes is None:
            self._read()
        assert self._shapes is not None
        t0 = time.perf_counter()
        broken = 0
        if envelope:
            triangles = _triangulate(self._shapes[component_id], deflection=voxel_mm / 4)
            solid = envelope_from_triangles(triangles, voxel=voxel_mm, closing=closing_mm)
            origin, cell, fraction = envelope_occupancy(solid, cell_mm)
        else:
            wanted = set(part_paths) if part_paths is not None else None
            shapes = [
                shp
                for part, shp in zip(component.parts, self._shapes[component_id], strict=True)
                if wanted is None or part.path in wanted
            ]
            triangles = _triangulate(shapes, deflection=max(cell_mm / 8, 0.1))
            origin, fraction, broken = solid_occupancy(triangles, cell_mm)
            cell = cell_mm
        shape = occupancy_to_shape(origin, cell, fraction, axes, origin_cad_m, MM)
        self.progress(
            f"  forma de '{component_id}': {len(shape.weights_m3)} celdas de {cell:g} mm, "
            f"{shape.volume_m3 * 1000:.3f} L ({time.perf_counter() - t0:.1f} s)"
        )
        if self.use_cache:
            try:
                cache.parent.mkdir(parents=True, exist_ok=True)
                cache.write_bytes(f"{broken:<12d}".encode() + shape_to_bytes(shape))
            except OSError:
                pass
        return shape, broken

    def display_mesh(
        self,
        component_id: str,
        *,
        axes: AxesMap,
        origin_cad_m: Vec3,
        grid_mm: float = DEFAULT_CAD_GRID_M / MM,
    ) -> Mesh:
        """Malla de todas las piezas del componente para el visor 3D, en el marco del ROV (m),
        simplificada a `grid_mm` y con normales suavizadas por cara del CAD."""
        key = (
            "mesh",
            MESH_VERSION,
            component_id,
            f"{grid_mm:g}",
            axes.spec,
            ",".join(f"{v:.9g}" for v in origin_cad_m),
        )
        cache = self._cache_file(*key).with_suffix(".malla")
        if self.use_cache and cache.is_file():
            try:
                return mesh_from_bytes(cache.read_bytes())
            except (OSError, ValueError):
                pass
        if self._shapes is None:
            self._read()
        assert self._shapes is not None
        t0 = time.perf_counter()
        triangles, faces = _face_triangles(
            self._shapes[component_id],
            deflection=DISPLAY_DEFLECTION_MM,
            angle=DISPLAY_ANGLE_RAD,
            remesh=True,
        )
        points = triangles.reshape(-1, 3) * MM - np.asarray(origin_cad_m)
        rov = np.empty_like(points)
        for row, (col, sign) in enumerate(axes.rows):
            rov[:, row] = sign * points[:, col]
        # Los cambios de ejes son rotaciones: la orientación de los triángulos se conserva.
        mesh = cad_mesh(rov.reshape(-1, 3, 3), faces, grid_mm * MM)
        self.progress(
            f"  malla de '{component_id}': {mesh.triangle_count} triángulos "
            f"({time.perf_counter() - t0:.1f} s)"
        )
        if self.use_cache:
            try:
                cache.parent.mkdir(parents=True, exist_ok=True)
                cache.write_bytes(mesh_to_bytes(mesh))
            except OSError:
                pass
        return mesh

    # --- lectura con OpenCascade ------------------------------------------------------

    def _read(self) -> None:
        _ocp()
        from OCP.BRepGProp import BRepGProp
        from OCP.collections import Sequence_TDF_Label
        from OCP.GProp import GProp_GProps
        from OCP.IFSelect import IFSelect_RetDone
        from OCP.STEPCAFControl import STEPCAFControl_Reader
        from OCP.TCollection import TCollection_ExtendedString
        from OCP.TDataStd import TDataStd_Name
        from OCP.TDF import TDF_Label
        from OCP.TDocStd import TDocStd_Document
        from OCP.XCAFDoc import XCAFDoc_DocumentTool

        size_mb = self.path.stat().st_size / 1e6
        self.progress(f"Leyendo {self.path.name} ({size_mb:.0f} MB); puede tardar unos minutos...")
        t0 = time.perf_counter()
        doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
        reader = STEPCAFControl_Reader()
        reader.SetNameMode(True)
        if reader.ReadFile(str(self.path)) != IFSelect_RetDone:
            raise StepError(f"No se pudo leer el STEP: {self.path}")
        if not reader.Transfer(doc):
            raise StepError(f"No se pudo transferir el STEP: {self.path}")
        tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())

        def name_of(label: Any) -> str:
            attr = TDataStd_Name()
            if label.FindAttribute(TDataStd_Name.GetID_s(), attr):
                return str(attr.Get().ToExtString())
            return "sin_nombre"

        free = Sequence_TDF_Label()
        tool.GetFreeShapes(free)
        roots = list(free)
        if len(roots) != 1:
            raise StepError(f"Se esperaba un ensamblaje raíz y hay {len(roots)}")
        root = roots[0]
        root_name = name_of(root)

        # (nombre limpio, [(ruta de pieza, shape colocada)])
        top_level: list[tuple[str, list[tuple[str, Any]]]] = []

        def collect(label: Any, loc: Any, names: list[str], out: list[tuple[str, Any]]) -> None:
            if tool.IsAssembly_s(label):
                comps = Sequence_TDF_Label()
                tool.GetComponents_s(label, comps, False)
                for comp in comps:
                    ref = TDF_Label()
                    tool.GetReferredShape_s(comp, ref)
                    sub_name = clean_name(name_of(ref), root_name)
                    sub_loc = loc.Multiplied(tool.GetLocation_s(comp))
                    collect(ref, sub_loc, [*names, sub_name], out)
            else:
                out.append(("/".join(names), tool.GetShape_s(label).Moved(loc)))

        if tool.IsAssembly_s(root):
            comps = Sequence_TDF_Label()
            tool.GetComponents_s(root, comps, False)
            for comp in comps:
                ref = TDF_Label()
                tool.GetReferredShape_s(comp, ref)
                name = clean_name(name_of(ref), root_name)
                parts: list[tuple[str, Any]] = []
                collect(ref, tool.GetLocation_s(comp), [name], parts)
                top_level.append((name, parts))
        else:
            top_level.append(
                (clean_name(root_name), [(clean_name(root_name), tool.GetShape_s(root))])
            )

        self.progress(f"  {len(top_level)} componentes ({time.perf_counter() - t0:.0f} s)")
        ids = unique_ids([name for name, _ in top_level])
        components: list[CadComponent] = []
        shapes: dict[str, list[Any]] = {}
        warnings: list[str] = []
        for comp_id, (name, parts) in zip(ids, top_level, strict=True):
            cad_parts: list[CadPart] = []
            for path, shape in parts:
                props = GProp_GProps()
                BRepGProp.VolumeProperties_s(shape, props)
                volume = props.Mass()
                if volume < 0:
                    warnings.append(f"{comp_id}: '{path}' tiene la orientación invertida")
                    volume = -volume
                if volume == 0:
                    warnings.append(f"{comp_id}: '{path}' no tiene volumen (¿superficie?)")
                c = props.CentreOfMass()
                cad_parts.append(CadPart(path, volume * MM3, (c.X() * MM, c.Y() * MM, c.Z() * MM)))
            components.append(CadComponent(id=comp_id, name=name, parts=tuple(cad_parts)))
            shapes[comp_id] = [shape for _, shape in parts]

        self.progress(f"  volúmenes calculados ({time.perf_counter() - t0:.0f} s)")
        self._shapes = shapes
        self._model = CadModel(
            source_name=self.path.name,
            sha256=self.sha256,
            root_name=root_name,
            components=tuple(components),
            warnings=tuple(warnings),
        )


def _triangulate(shapes: list[Any], deflection: float) -> np.ndarray:
    return _face_triangles(shapes, deflection=deflection, angle=0.2)[0]


def _face_triangles(
    shapes: list[Any], *, deflection: float, angle: float, remesh: bool = False
) -> tuple[np.ndarray, np.ndarray]:
    """Triángulos (n, 3, 3) en mm, con la normal hacia fuera, y la cara del CAD de cada uno.

    Con `remesh` se descarta antes el mallado que tuviera la pieza (OpenCascade no lo hace
    más grueso por sí solo)."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    chunks: list[np.ndarray] = []
    face_ids: list[np.ndarray] = []
    for shape in shapes:
        if remesh:
            BRepTools.Clean_s(shape)
        BRepMesh_IncrementalMesh(shape, deflection, False, angle, True)
        explorer = TopExp_Explorer(shape, TopAbs_FACE)
        while explorer.More():
            face = TopoDS.Face(explorer.Current())
            loc = TopLoc_Location()
            tri = BRep_Tool.Triangulation_s(face, loc)
            if tri is not None and tri.NbTriangles() > 0:
                trsf = loc.Transformation()
                nodes = np.empty((tri.NbNodes(), 3))
                for i in range(1, tri.NbNodes() + 1):
                    p = tri.Node(i).Transformed(trsf)
                    nodes[i - 1] = (p.X(), p.Y(), p.Z())
                idx = np.array(
                    [tri.Triangle(i).Get() for i in range(1, tri.NbTriangles() + 1)], dtype=int
                )
                # Normales hacia fuera: las caras invertidas (y las colocadas con una simetría)
                # tienen los triángulos al revés.
                if (face.Orientation() == TopAbs_REVERSED) != trsf.IsNegative():
                    idx = idx[:, ::-1]
                chunks.append(nodes[idx - 1])
                face_ids.append(np.full(len(idx), len(face_ids), dtype=np.int64))
            explorer.Next()
    if not chunks:
        raise StepError("El componente no tiene caras que triangular")
    return np.concatenate(chunks), np.concatenate(face_ids)
