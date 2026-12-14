"""Motor físico puro de ROV Engineering Lab.

Regla de dependencias: este paquete no importa nada del resto de `rovlab` ni de
frameworks web o de base de datos (lo comprueba tests/unit/test_architecture.py).
"""

from rovlab.physics.hydrostatics import (
    Attitude,
    Contribution,
    HydrostaticResult,
    compute,
    equilibrium_attitude,
    righting_moment_curve,
)
from rovlab.physics.identification import cg_from_supports, volume_from_apparent_mass
from rovlab.physics.model import (
    STANDARD_GRAVITY,
    Component,
    DisplacementType,
    Environment,
    ExternalLoad,
    InputError,
    RovConfiguration,
    Source,
    Vec3,
)
from rovlab.physics.notices import Notice, Severity
from rovlab.physics.version import ENGINE_VERSION

__all__ = [
    "ENGINE_VERSION",
    "STANDARD_GRAVITY",
    "Attitude",
    "Component",
    "Contribution",
    "DisplacementType",
    "Environment",
    "ExternalLoad",
    "HydrostaticResult",
    "InputError",
    "Notice",
    "RovConfiguration",
    "Severity",
    "Source",
    "Vec3",
    "cg_from_supports",
    "compute",
    "equilibrium_attitude",
    "righting_moment_curve",
    "volume_from_apparent_mass",
]
