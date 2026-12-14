from __future__ import annotations

import pytest

from rovlab.units import Quantity, UnitError, parse_number, to_si


@pytest.mark.parametrize(
    ("value", "unit", "quantity", "expected"),
    [
        (250, "g", Quantity.MASS, 0.25),
        (1.5, "L", Quantity.VOLUME, 0.0015),
        (1.5, "l", Quantity.VOLUME, 0.0015),
        (1000, "cm³", Quantity.VOLUME, 0.001),
        (1e9, "mm3", Quantity.VOLUME, 1.0),
        (340, "mm", Quantity.LENGTH, 0.34),
        (1.025, "g/cm3", Quantity.DENSITY, 1025.0),
        (2, "kgf", Quantity.FORCE, 19.6133),
    ],
)
def test_to_si(value: float, unit: str, quantity: Quantity, expected: float) -> None:
    assert to_si(value, unit, quantity) == pytest.approx(expected)


def test_unit_must_match_quantity() -> None:
    with pytest.raises(UnitError):
        to_si(1, "mm", Quantity.MASS)


@pytest.mark.parametrize(
    ("text", "expected"),
    [("1,5", 1.5), ("1.5", 1.5), ("-0,25", -0.25), (" 12 ", 12.0), ("1e-3", 0.001)],
)
def test_parse_number(text: str, expected: float) -> None:
    assert parse_number(text) == pytest.approx(expected)


@pytest.mark.parametrize("text", ["", "1.234,5", "1,2,3", "abc", "inf"])
def test_parse_number_rejects_ambiguous_or_invalid(text: str) -> None:
    with pytest.raises(ValueError):
        parse_number(text)
