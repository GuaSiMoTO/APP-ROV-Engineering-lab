"""Conversión explícita de unidades a SI.

Principio: nunca se asume una unidad. Quien llama indica la magnitud y la unidad; si la
unidad no es válida para esa magnitud, se rechaza.
"""

from __future__ import annotations

import math
from enum import StrEnum


class Quantity(StrEnum):
    MASS = "masa"
    VOLUME = "volumen"
    LENGTH = "longitud"
    DENSITY = "densidad"
    FORCE = "fuerza"


SI_UNIT: dict[Quantity, str] = {
    Quantity.MASS: "kg",
    Quantity.VOLUME: "m3",
    Quantity.LENGTH: "m",
    Quantity.DENSITY: "kg/m3",
    Quantity.FORCE: "N",
}

_FACTORS: dict[Quantity, dict[str, float]] = {
    Quantity.MASS: {"kg": 1.0, "g": 1e-3},
    Quantity.VOLUME: {
        "m3": 1.0,
        "l": 1e-3,
        "dm3": 1e-3,
        "cm3": 1e-6,
        "ml": 1e-6,
        "mm3": 1e-9,
    },
    Quantity.LENGTH: {"m": 1.0, "cm": 1e-2, "mm": 1e-3},
    Quantity.DENSITY: {"kg/m3": 1.0, "g/cm3": 1e3, "kg/l": 1e3, "g/l": 1.0},
    Quantity.FORCE: {"n": 1.0, "kgf": 9.80665},
}


class UnitError(ValueError):
    pass


def normalize_unit(unit: str) -> str:
    u = unit.strip().lower().replace(" ", "")
    u = u.replace("³", "3").replace("^3", "3").replace("ℓ", "l")
    return u


def factor(quantity: Quantity, unit: str) -> float:
    """Factor para pasar `unit` a SI. Lanza UnitError si no aplica a la magnitud."""
    u = normalize_unit(unit)
    factors = _FACTORS[quantity]
    if u not in factors:
        valid = ", ".join(factors)
        raise UnitError(f"Unidad '{unit}' no válida para {quantity.value} (válidas: {valid})")
    return factors[u]


def to_si(value: float, unit: str, quantity: Quantity) -> float:
    return value * factor(quantity, unit)


def parse_number(text: str) -> float:
    """Interpreta un número escrito con coma o punto decimal.

    Admite "1,5", "1.5", "-0,25" y "1e-3". Rechaza separadores de miles ("1.234,5")
    porque son ambiguos: es preferible un error a un valor 1000 veces mal.
    """
    t = text.strip().replace(" ", "")
    if not t:
        raise ValueError("valor vacío")
    if "," in t and "." in t:
        raise ValueError(f"'{text}' es ambiguo: usa solo coma o solo punto decimal, sin miles")
    if t.count(",") > 1:
        raise ValueError(f"'{text}' tiene varias comas")
    t = t.replace(",", ".")
    try:
        value = float(t)
    except ValueError:
        raise ValueError(f"'{text}' no es un número") from None
    if not math.isfinite(value):
        raise ValueError(f"'{text}' no es un número finito")
    return value
