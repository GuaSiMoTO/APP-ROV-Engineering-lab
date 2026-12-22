"""Proceso aparte que lee un STEP para el servidor (incremento 11).

    python -m rovlab.cad.step_worker peticion.json

OpenCascade no suelta el GIL: dentro del servidor lo dejaría sin responder durante los
minutos que tarda en leer un STEP grande. Aquí va en su propio proceso, que el servidor
lanza y lee línea a línea. Cada mensaje es una línea `@@rovlab {json}` en la salida
estándar (OpenCascade también escribe en ella, y esas líneas se ignoran):

- `{"type": "progress", "message": ...}`: lo que está haciendo;
- `{"type": "stage", "done": n, "total": m, "label": ...}`: avance de una fase;
- `{"type": "result", ...}`: el resultado (último mensaje si todo va bien);
- `{"type": "error", "message": ...}`: no se ha podido (y sale con código 1).

Petición (JSON): `action` ("analyze" o "generate"), `step_path`, `step_name`, `sha256`,
`cache_dir` y, para "generate", `rules_text`, `axes`, `origin_mm`, `options` y `out_dir`.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

MARKER = "@@rovlab "
CSV_NAME = "componentes.csv"
SHAPES_NAME = "componentes.rovformas"


def emit(message: dict[str, Any]) -> None:
    sys.stdout.write(MARKER + json.dumps(message, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def run(request: dict[str, Any]) -> dict[str, Any]:
    from rovlab.cad.frames import parse_axes
    from rovlab.cad.model import model_to_dict
    from rovlab.cad.step_import import StepImportOptions, run_step_import
    from rovlab.cad.step_reader import StepSession
    from rovlab.importers.step_rules import parse_rules

    session = StepSession(
        Path(request["step_path"]),
        cache_dir=Path(request["cache_dir"]),
        sha256=request.get("sha256"),
        progress=lambda text: emit({"type": "progress", "message": text}),
    )
    if request["action"] == "analyze":
        return {"type": "result", "model": model_to_dict(session.model())}

    ruleset = parse_rules(request["rules_text"])
    if ruleset.errors:
        return {"type": "result", "errors": [str(i) for i in ruleset.errors], "warnings": []}
    origin_mm = request.get("origin_mm") or [0.0, 0.0, 0.0]
    out = run_step_import(
        session,
        ruleset.rules,
        parse_axes(request["axes"]),
        (origin_mm[0] / 1000, origin_mm[1] / 1000, origin_mm[2] / 1000),
        StepImportOptions.from_dict(request.get("options") or {}),
        lambda done, total, label: emit(
            {"type": "stage", "done": done, "total": total, "label": label}
        ),
        step_name=request.get("step_name"),
    )
    warnings = [*out.model_warnings, *(str(i) for i in (*ruleset.issues, *out.resolution.warnings))]
    errors = [str(i) for i in out.resolution.errors]
    result: dict[str, Any] = {"type": "result", "errors": errors, "warnings": warnings}
    if out.csv_text is None:
        return result
    out_dir = Path(request["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / CSV_NAME).write_text(out.csv_text, encoding="utf-8-sig", newline="")
    if out.shapes_bytes is not None:
        (out_dir / SHAPES_NAME).write_bytes(out.shapes_bytes)
    components = out.resolution.components
    result |= {
        "components": len(components),
        "mass_kg": sum(c.mass_kg for c in components),
        "volume_m3": sum(c.volume_m3 for c in components),
        "excluded": out.resolution.excluded,
        "shapes": [
            {
                "name": s.name,
                "cells": s.cells,
                "volume_m3": s.volume_m3,
                "csv_volume_m3": s.csv_volume_m3,
                "triangles": s.triangles,
            }
            for s in out.shapes
        ],
        "has_shapes": out.shapes_bytes is not None,
    }
    return result


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("uso: python -m rovlab.cad.step_worker peticion.json", file=sys.stderr)
        return 2
    try:
        request = json.loads(Path(args[0]).read_text(encoding="utf-8"))
        emit(run(request))
    except Exception as exc:  # cualquier fallo se le cuenta al servidor
        known = {"StepError", "VoxelError", "InputError", "AxesError", "OSError"}
        name = type(exc).__name__
        emit({"type": "error", "message": str(exc) if name in known else f"{name}: {exc}"})
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
