"""Escritor mínimo de glTF 2.0 binario (.glb) para el visor 3D, sin dependencias.

Un nodo raíz «ROV» gira el marco del ROV (Z arriba) al de glTF (Y arriba); cada componente
es un nodo hijo con su malla y, en `extras`, su identificador y sus datos, para que el visor
sepa qué se ha pulsado. Las unidades son metros, como pide glTF.
"""

from __future__ import annotations

import json
import math
import struct
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from rovlab.cad.mesh import Mesh

GLB_MAGIC = 0x46546C67  # «glTF»
CHUNK_JSON = 0x4E4F534A
CHUNK_BIN = 0x004E4942
FLOAT = 5126
UNSIGNED_INT = 5125
ARRAY_BUFFER = 34962
ELEMENT_ARRAY_BUFFER = 34963

# De Z arriba (ROV) a Y arriba (glTF): −90° alrededor de X.
Z_UP_TO_Y_UP = (-math.sqrt(0.5), 0.0, 0.0, math.sqrt(0.5))


@dataclass(frozen=True, slots=True)
class MeshNode:
    name: str
    mesh: Mesh
    color: tuple[float, float, float, float] = (0.7, 0.7, 0.7, 1.0)
    extras: dict[str, Any] = field(default_factory=lambda: {})


def _pad(data: bytes, filler: bytes) -> bytes:
    return data + filler * (-len(data) % 4)


def glb_bytes(nodes: Sequence[MeshNode], *, extras: dict[str, Any] | None = None) -> bytes:
    """Fichero .glb con un nodo por componente (los que no tienen triángulos se omiten)."""
    binary = bytearray()
    buffer_views: list[dict[str, Any]] = []
    accessors: list[dict[str, Any]] = []

    def add_view(data: bytes, target: int) -> int:
        buffer_views.append(
            {"buffer": 0, "byteOffset": len(binary), "byteLength": len(data), "target": target}
        )
        binary.extend(_pad(data, b"\x00"))
        return len(buffer_views) - 1

    gltf_nodes: list[dict[str, Any]] = []
    meshes: list[dict[str, Any]] = []
    materials: list[dict[str, Any]] = []
    for node in nodes:
        mesh = node.mesh
        if mesh.triangle_count == 0:
            continue
        pos = np.ascontiguousarray(mesh.positions, dtype="<f4")
        ind = np.ascontiguousarray(mesh.indices, dtype="<u4")
        accessors.append(
            {
                "bufferView": add_view(pos.tobytes(), ARRAY_BUFFER),
                "componentType": FLOAT,
                "count": len(pos),
                "type": "VEC3",
                "min": [float(v) for v in pos.min(axis=0)],
                "max": [float(v) for v in pos.max(axis=0)],
            }
        )
        position = len(accessors) - 1
        accessors.append(
            {
                "bufferView": add_view(ind.tobytes(), ELEMENT_ARRAY_BUFFER),
                "componentType": UNSIGNED_INT,
                "count": len(ind),
                "type": "SCALAR",
            }
        )
        indices = len(accessors) - 1
        attributes: dict[str, int] = {"POSITION": position}
        if mesh.normals is not None:
            nor = np.ascontiguousarray(mesh.normals, dtype="<f4")
            accessors.append(
                {
                    "bufferView": add_view(nor.tobytes(), ARRAY_BUFFER),
                    "componentType": FLOAT,
                    "count": len(nor),
                    "type": "VEC3",
                }
            )
            attributes["NORMAL"] = len(accessors) - 1
        materials.append(
            {
                "name": node.name,
                "pbrMetallicRoughness": {
                    "baseColorFactor": list(node.color),
                    "metallicFactor": 0.0,
                    "roughnessFactor": 0.8,
                },
                **({"alphaMode": "BLEND"} if node.color[3] < 1 else {}),
            }
        )
        meshes.append(
            {
                "name": node.name,
                "primitives": [
                    {
                        "attributes": attributes,
                        "indices": indices,
                        "material": len(materials) - 1,
                    }
                ],
            }
        )
        gltf_nodes.append({"name": node.name, "mesh": len(meshes) - 1, "extras": node.extras})

    children = list(range(1, len(gltf_nodes) + 1))
    root = {"name": "ROV", "rotation": list(Z_UP_TO_Y_UP), "children": children}
    document: dict[str, Any] = {
        "asset": {"version": "2.0", "generator": "ROV Engineering Lab"},
        "scene": 0,
        "scenes": [{"name": "ROV", "nodes": [0], "extras": extras or {}}],
        "nodes": [root, *gltf_nodes],
    }
    if meshes:
        document |= {
            "meshes": meshes,
            "materials": materials,
            "accessors": accessors,
            "bufferViews": buffer_views,
            "buffers": [{"byteLength": len(binary)}],
        }
    json_chunk = _pad(json.dumps(document, ensure_ascii=False).encode("utf-8"), b" ")
    chunks = struct.pack("<II", len(json_chunk), CHUNK_JSON) + json_chunk
    if meshes:
        chunks += struct.pack("<II", len(binary), CHUNK_BIN) + bytes(binary)
    return struct.pack("<III", GLB_MAGIC, 2, 12 + len(chunks)) + chunks


def read_glb(data: bytes) -> tuple[dict[str, Any], bytes]:
    """JSON y binario de un .glb (para las pruebas y para comprobar ficheros)."""
    magic, version, length = struct.unpack_from("<III", data, 0)
    if magic != GLB_MAGIC or version != 2 or length != len(data):
        raise ValueError("No es un fichero .glb válido")
    offset = 12
    document: dict[str, Any] = {}
    binary = b""
    while offset < length:
        size, kind = struct.unpack_from("<II", data, offset)
        chunk = data[offset + 8 : offset + 8 + size]
        if kind == CHUNK_JSON:
            document = json.loads(chunk.decode("utf-8"))
        elif kind == CHUNK_BIN:
            binary = chunk
        offset += 8 + size
    return document, binary
