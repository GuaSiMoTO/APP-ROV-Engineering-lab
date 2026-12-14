"""Huella reproducible de las entradas de un cálculo."""

from __future__ import annotations

import dataclasses
import hashlib
import json

from rovlab.physics.model import Environment, RovConfiguration


def input_hash(config: RovConfiguration, environment: Environment) -> str:
    """SHA-256 del contenido canónico de las entradas.

    El nombre de la configuración no forma parte de la huella: dos configuraciones con
    los mismos componentes, cargas y entorno producen el mismo resultado. El orden de los
    componentes tampoco: se ordenan por su representación canónica.
    """
    components = sorted(
        json.dumps(dataclasses.asdict(c), sort_keys=True) for c in config.components
    )
    loads = sorted(
        json.dumps(dataclasses.asdict(load), sort_keys=True) for load in config.external_loads
    )
    env = dataclasses.asdict(environment)
    env.pop("name", None)
    canonical = json.dumps(
        {"components": components, "external_loads": loads, "environment": env},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
