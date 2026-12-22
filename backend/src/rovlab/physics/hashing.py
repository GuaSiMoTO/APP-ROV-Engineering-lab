"""Huella reproducible de las entradas de un cálculo."""

from __future__ import annotations

import dataclasses
import hashlib
import json
from typing import Any, cast

from rovlab.physics.model import Environment, RovConfiguration

SIGNIFICANT_DIGITS = 12
"""Los números se redondean a 12 cifras significativas antes de calcular la huella: así el
ruido de coma flotante (pasar de m³ a L y volver, por ejemplo) no cambia la huella."""


def _rounded(value: Any) -> Any:
    if isinstance(value, float):
        return float(f"{value:.{SIGNIFICANT_DIGITS}g}")
    if isinstance(value, dict):
        mapping = cast(dict[str, Any], value)
        return {k: _rounded(v) for k, v in mapping.items()}
    if isinstance(value, (list, tuple)):
        items = cast(list[Any], value)
        return [_rounded(v) for v in items]
    return value


# Campos añadidos después de publicar informes: si están vacíos no entran en la huella, para
# que las huellas de antes sigan siendo las mismas.
_OPTIONAL_FIELDS = ("compression",)


def _canonical(obj: Any) -> str:
    data = dataclasses.asdict(obj)
    for name in _OPTIONAL_FIELDS:
        if data.get(name, 0) is None:
            del data[name]
    return json.dumps(_rounded(data), sort_keys=True)


def _canonical_content(config: RovConfiguration) -> dict[str, list[str]]:
    components = sorted(_canonical(c) for c in config.components)
    loads = sorted(_canonical(load) for load in config.external_loads)
    return {"components": components, "external_loads": loads}


def _sha256(data: object) -> str:
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def input_hash(config: RovConfiguration, environment: Environment) -> str:
    """SHA-256 del contenido canónico de las entradas.

    El nombre de la configuración no forma parte de la huella: dos configuraciones con
    los mismos componentes, cargas y entorno producen el mismo resultado. El orden de los
    componentes tampoco: se ordenan por su representación canónica.
    """
    env: dict[str, Any] = _rounded(dataclasses.asdict(environment))
    env.pop("name", None)
    return _sha256({**_canonical_content(config), "environment": env})


def content_hash(config: RovConfiguration) -> str:
    """Como `input_hash` pero sin el entorno: identifica el contenido de una configuración."""
    return _sha256(_canonical_content(config))
