from __future__ import annotations

import pytest

from rovlab.cad.frames import parse_axes
from rovlab.cad.model import CadComponent, CadModel, CadPart, Envelope
from rovlab.importers.csv_import import import_csv_text
from rovlab.importers.step_rules import (
    components_csv_text,
    envelope_components,
    parse_rules,
    resolve,
    rules_template_text,
)
from rovlab.physics import DisplacementType, Environment, Source, compute

AXES = parse_axes("x,y,z")  # identidad para que las cuentas sean legibles
L = 1e-3  # 1 litro en m³

MODEL = CadModel(
    source_name="test.step",
    sha256="0" * 64,
    root_name="Test",
    components=(
        CadComponent(
            "POD",
            "POD",
            (
                CadPart("POD/Tubo", 1.0 * L, (0.0, 0.0, 0.0)),
                CadPart("POD/Tapa", 0.1 * L, (0.2, 0.0, 0.0)),
                CadPart("POD/Tapa", 0.1 * L, (-0.2, 0.0, 0.0)),
                CadPart("POD/Tornillo", 0.001 * L, (0.0, 0.0, 0.05)),
            ),
        ),
        CadComponent("Bateria", "Bateria", (CadPart("Bateria", 1.2 * L, (0.05, 0.0, 0.0)),)),
        CadComponent("Motor #1", "Motor", (CadPart("Motor", 0.17 * L, (0.3, 0.1, -0.1)),)),
        CadComponent("Motor #2", "Motor", (CadPart("Motor", 0.17 * L, (0.3, -0.1, -0.1)),)),
        CadComponent("Espuma", "Espuma", (CadPart("Espuma", 2.0 * L, (-0.1, 0.0, 0.2)),)),
        CadComponent("Part1", "Part1", (CadPart("Part1", 0.001 * L, (0.1, 0.1, 0.0)),)),
    ),
)
ENVELOPES = {
    "POD": Envelope("POD", 6.0 * L, (0.0, 0.0, 0.0), 1e-3, 3e-3, contains=("Bateria",)),
}

RULES = """patron;tipo;volumen;masa [g];densidad [kg/m3];fuente_masa;grupo;notas
POD;estanco;envolvente;;;;carcasa;
POD/Tubo;;;;1190;fabricante;;PMMA
POD/Tapa;;;;2700;;;aluminio
POD/Tornillo;excluir;;;;;;
Bateria;estanco;;2500;;medido;energía;
Motor*;inundado;;470;;medido;propulsión;
Espuma;espuma;;;288;fabricante;flotación;R-3318
Part1;excluir;;;;;;
"""


def _resolve(rules: str = RULES):
    ruleset = parse_rules(rules)
    assert not ruleset.errors, [str(e) for e in ruleset.errors]
    return resolve(MODEL, ruleset.rules, ENVELOPES, AXES)


def _by_name(res, name: str):  # type: ignore[no-untyped-def]
    return next(c for c in res.components if c.name == name)


def test_envelope_components_from_rules() -> None:
    assert envelope_components(MODEL, parse_rules(RULES).rules) == ["POD"]


def test_subassembly_mass_from_part_densities_and_envelope_volume() -> None:
    res = _resolve()
    assert not res.errors
    pod = _by_name(res, "POD")
    # Tubo 1 L × 1190 + 2 tapas 0,1 L × 2700 ; tornillo excluido
    assert pod.mass_kg == pytest.approx(1.19 + 2 * 0.27)
    assert pod.mass_source is Source.ESTIMATED  # peor fuente entre fabricante y estimado
    assert pod.volume_m3 == pytest.approx(6.0 * L)
    assert pod.kind is DisplacementType.WATERTIGHT
    assert "pieza excluida: Tornillo" in pod.notes


def test_component_inside_envelope_contributes_only_mass() -> None:
    bat = _by_name(_resolve(), "Bateria")
    assert bat.mass_kg == pytest.approx(2.5)
    assert bat.mass_source is Source.MEASURED
    assert bat.volume_m3 == 0.0
    assert "dentro de la envolvente de 'POD'" in bat.notes


def test_fixed_mass_per_instance_and_wildcards() -> None:
    res = _resolve()
    motors = [c for c in res.components if c.name.startswith("Motor")]
    assert [m.mass_kg for m in motors] == pytest.approx([0.47, 0.47])
    assert motors[0].cg_m == pytest.approx((0.3, 0.1, -0.1))


def test_density_rule_and_exclusion() -> None:
    res = _resolve()
    foam = _by_name(res, "Espuma")
    assert foam.mass_kg == pytest.approx(0.576)
    assert foam.volume_m3 == pytest.approx(2.0 * L)
    assert "288 kg/m³" in foam.notes
    assert res.excluded == ["Part1"]


def test_first_matching_rule_wins() -> None:
    rules = RULES.replace(
        "Motor*;inundado;;470", "Motor #2;inundado;;500;;medido;;\nMotor*;inundado;;470"
    )
    res = _resolve(rules)
    assert _by_name(res, "Motor #2").mass_kg == pytest.approx(0.5)
    assert _by_name(res, "Motor #1").mass_kg == pytest.approx(0.47)


def test_missing_rules_are_reported_all_at_once() -> None:
    rules = "patron;tipo;densidad [kg/m3]\nPOD;estanco;\nMotor*;inundado;1000\n"
    res = _resolve(rules)
    messages = " | ".join(str(e) for e in res.errors)
    assert "'Bateria': ninguna regla" in messages
    assert "'POD': sin masa ni densidad para 4 pieza(s)" in messages
    assert "'Espuma'" in messages


def test_watertight_with_geometry_volume_warns() -> None:
    rules = RULES.replace("POD;estanco;envolvente", "POD;estanco;geometria")
    res = resolve(MODEL, parse_rules(rules).rules, {}, AXES)
    assert any("volumen = envolvente" in str(w) for w in res.warnings)


@pytest.mark.parametrize(
    ("rules", "message"),
    [
        ("patron;tipo;masa [kg]\nX;solido;1\n", "fuente_masa"),
        (
            "patron;tipo;masa [kg];densidad [kg/m3];fuente_masa\nX;solido;1;1000;medido\n",
            "no las dos",
        ),
        ("patron;tipo\nX;flotador\n", "tipo"),
        ("patron;volumen\nX;interior\n", "volumen"),
        ("patron;masa\nX;1\n", "unidad"),
    ],
)
def test_invalid_rules(rules: str, message: str) -> None:
    errors = [str(e) for e in parse_rules(rules).errors]
    assert errors and message in errors[0]


def test_axes_are_applied() -> None:
    ruleset = parse_rules(RULES)
    res = resolve(MODEL, ruleset.rules, ENVELOPES, parse_axes("z,x,y"))
    # CAD (0,3; 0,1; −0,1) -> ROV (x=z_cad, y=x_cad, z=y_cad)
    assert _by_name(res, "Motor #1").cg_m == pytest.approx((-0.1, 0.3, 0.1))


def test_generated_csv_feeds_the_calculator() -> None:
    res = _resolve()
    imported = import_csv_text(components_csv_text(res.components))
    assert not imported.errors, [str(e) for e in imported.errors]
    assert imported.config is not None
    assert len(imported.config.components) == 5
    result = compute(imported.config, Environment(1000.0))
    expected_mass = 1.19 + 0.54 + 2.5 + 0.94 + 0.576
    assert result.total_mass_kg == pytest.approx(expected_mass, abs=1e-3)
    assert result.displaced_volume_m3 == pytest.approx((6.0 + 0.34 + 2.0) * L, abs=1e-6)


def test_rules_template_lists_components_and_subassembly_parts() -> None:
    text = rules_template_text(MODEL)
    lines = text.splitlines()
    assert lines[0].startswith("patron;tipo;volumen")
    patterns = [line.split(";")[0] for line in lines[1:] if not line.startswith("#")]
    assert patterns == [
        "POD",
        "POD/Tubo",
        "POD/Tapa",
        "POD/Tornillo",
        "Bateria",
        "Motor",
        "Espuma",
        "Part1",
    ]
    # La plantilla se lee sin errores (vacía de datos, pero válida)
    assert not parse_rules(text).errors
