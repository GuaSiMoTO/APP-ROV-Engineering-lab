from __future__ import annotations

from dataclasses import replace

import pytest

from helpers import make_component
from rovlab.domain.compare import DiffStatus, compare_configurations
from rovlab.physics import RovConfiguration


def _base() -> RovConfiguration:
    return RovConfiguration(
        (
            make_component("casco", mass_kg=8.0, volume_m3=0.01),
            make_component("plomo", mass_kg=0.5, volume_m3=0.0),
            make_component("plomo", mass_kg=0.5, volume_m3=0.0, cg=(0.1, 0, 0)),
            make_component("batería", mass_kg=2.0, volume_m3=0.001),
        )
    )


def test_identical_configurations_have_no_changes() -> None:
    diffs = compare_configurations([_base(), _base()])
    assert [d.status for d in diffs] == [DiffStatus.SAME] * 4
    assert [d.key for d in diffs] == ["casco", "plomo", "plomo #2", "batería"]


def test_changes_additions_and_removals() -> None:
    a = _base()
    comps = list(a.components)
    comps[3] = replace(comps[3], cg_m=(0.04, 0.0, 0.0))  # batería movida
    comps[2] = replace(comps[2], installed=False)  # segundo plomo quitado del cálculo
    del comps[1]  # primer plomo borrado: el «plomo #2» de A pasa a ser «plomo» en B
    comps.append(make_component("espuma popa", mass_kg=0.1, volume_m3=0.0005))
    b = RovConfiguration(tuple(comps))
    diffs = {d.key: d for d in compare_configurations([a, b])}

    assert diffs["batería"].status is DiffStatus.CHANGED
    assert diffs["batería"].changed_fields == ("cg_m", "cb_m")
    assert diffs["espuma popa"].status is DiffStatus.ADDED
    assert diffs["espuma popa"].indexes == (None, 3)
    assert diffs["plomo #2"].status is DiffStatus.REMOVED
    # Emparejado por orden: el «plomo» de B es el antiguo segundo plomo
    assert set(diffs["plomo"].changed_fields) == {"installed", "cg_m", "cb_m"}


def test_three_way_comparison_uses_a_as_reference() -> None:
    a = _base()
    b = RovConfiguration((*a.components, make_component("extra", mass_kg=1)))
    c = RovConfiguration(a.components[:-1])
    diffs = {d.key: d for d in compare_configurations([a, b, c])}
    assert diffs["extra"].status is DiffStatus.ADDED and diffs["extra"].indexes == (None, 4, None)
    assert diffs["batería"].status is DiffStatus.REMOVED


def test_needs_two_configurations() -> None:
    with pytest.raises(ValueError):
        compare_configurations([_base()])
