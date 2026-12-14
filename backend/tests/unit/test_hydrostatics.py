from __future__ import annotations

import math

import pytest

from helpers import make_component
from rovlab.physics import (
    DisplacementType,
    Environment,
    ExternalLoad,
    InputError,
    RovConfiguration,
    compute,
    equilibrium_attitude,
    righting_moment_curve,
)
from rovlab.physics.hashing import input_hash

FRESH = Environment(water_density_kg_m3=1000.0)


def codes(config: RovConfiguration, env: Environment = FRESH, **kw: float) -> set[str]:
    return {n.code for n in compute(config, env, **kw).notices}


class TestAttitude:
    def test_combined_offsets_align_offset_with_vertical(self) -> None:
        d = (0.012, -0.007, 0.05)
        att = equilibrium_attitude(d)
        assert att is not None
        # Aplicar la rotación (escora y después cabeceo) debe dejar d vertical.
        heel, bow_up = att.heel_starboard_rad, att.bow_up_rad
        dx, dy, dz = d
        y1 = dy * math.cos(heel) - dz * math.sin(heel)
        z1 = dy * math.sin(heel) + dz * math.cos(heel)
        pitch = -bow_up  # rotación positiva sobre Y (babor) baja la proa
        x2 = dx * math.cos(pitch) + z1 * math.sin(pitch)
        assert x2 == pytest.approx(0.0, abs=1e-15)
        assert y1 == pytest.approx(0.0, abs=1e-15)

    def test_stern_down_scenario(self) -> None:
        # CB por delante del CG -> proa arriba (la popa cae)
        att = equilibrium_attitude((0.02, 0.0, 0.06))
        assert att is not None and att.bow_up_deg > 0

    def test_rounding_noise_in_height_is_not_stability(self) -> None:
        # Encontrado por hypothesis: d_z = 1e-16 por redondeo no debe dar "escora 90°".
        assert equilibrium_attitude((0.0, 0.01, 1e-16)) is None
        assert equilibrium_attitude((0.0, 0.01, 5e-7)) is None

    def test_coincident_centres_is_indifferent(self) -> None:
        config = RovConfiguration((make_component(cg=(0.1, 0.0, 0.0), cb=(0.1, 0.0, 0.0)),))
        r = compute(config, FRESH)
        assert r.attitude is None
        assert "indifferent_equilibrium" in {n.code for n in r.notices}


class TestStability:
    def test_stiffness_is_buoyancy_times_bg(self) -> None:
        config = RovConfiguration((make_component(volume_m3=0.01, cb=(0.0, 0.0, 0.05)),))
        r = compute(config, FRESH)
        assert r.righting_stiffness_nm_per_rad == pytest.approx(r.buoyancy_n * 0.05)

    def test_righting_curve(self) -> None:
        config = RovConfiguration((make_component(volume_m3=0.01, cb=(0.0, 0.0, 0.05)),))
        r = compute(config, FRESH)
        curve = dict(righting_moment_curve(r, [0, 30, 90]))
        k = r.righting_stiffness_nm_per_rad
        assert k is not None
        assert curve[0] == pytest.approx(0.0)
        assert curve[30] == pytest.approx(k * 0.5)
        assert curve[90] == pytest.approx(k)

    def test_bg_minimum(self) -> None:
        config = RovConfiguration((make_component(cb=(0.0, 0.0, 0.02)),))
        assert "bg_below_minimum" in codes(config, bg_min_m=0.03)
        assert "bg_below_minimum" not in codes(config, bg_min_m=0.01)


class TestExternalLoads:
    def test_load_enters_vertical_balance(self) -> None:
        config = RovConfiguration(
            (make_component(mass_kg=1.0, volume_m3=0.002, cb=(0.0, 0.0, 0.05)),),
            (ExternalLoad("sumidero", -9.80665, (0.0, 0.0, 0.0)),),
        )
        r = compute(config, FRESH)
        assert r.net_buoyancy_kg == pytest.approx(2.0 - 1.0 - 1.0)
        assert "external_loads" in {n.code for n in r.notices}

    def test_off_centre_load_tilts_vehicle(self) -> None:
        # Tirar hacia abajo de la proa: la proa baja.
        config = RovConfiguration(
            (make_component(mass_kg=1.0, volume_m3=0.002, cb=(0.0, 0.0, 0.05)),),
            (ExternalLoad("cabo proa", -2.0, (0.2, 0.0, 0.0)),),
        )
        r = compute(config, FRESH)
        assert r.attitude is not None and r.attitude.bow_up_deg < 0

    def test_no_upward_force(self) -> None:
        config = RovConfiguration(
            (make_component(volume_m3=0.001),),
            (ExternalLoad("tirón", -100.0, (0.0, 0.0, 0.0)),),
        )
        r = compute(config, FRESH)
        assert r.attitude is None
        assert "no_upward_force" in {n.code for n in r.notices}


class TestContributions:
    def test_pitch_moments_sum_to_buoyancy_times_dx(self) -> None:
        config = RovConfiguration(
            (
                make_component("a", mass_kg=3.0, volume_m3=0.002, cg=(0.2, 0.1, -0.1)),
                make_component("b", mass_kg=1.0, volume_m3=0.004, cg=(-0.1, 0.0, 0.2)),
                make_component(
                    "c", mass_kg=2.0, volume_m3=0.001, cg=(0.0, -0.1, 0.0), cb=(0.05, 0, 0.02)
                ),
            )
        )
        r = compute(config, FRESH)
        pitch = math.fsum(c.pitch_moment_nm for c in r.contributions)
        heel = math.fsum(c.heel_moment_nm for c in r.contributions)
        assert pitch == pytest.approx(r.buoyancy_n * r.cb_minus_cg_m[0])
        assert heel == pytest.approx(r.buoyancy_n * r.cb_minus_cg_m[1])
        assert math.fsum(c.net_buoyancy_kg for c in r.contributions) == pytest.approx(
            r.net_buoyancy_kg
        )


class TestNotices:
    def test_trapped_air_and_missing_cb(self) -> None:
        config = RovConfiguration(
            (
                make_component("aire", kind=DisplacementType.TRAPPED_AIR, mass_kg=0.0001),
                make_component("carcasa", kind=DisplacementType.WATERTIGHT, cb=None),
                make_component("espuma", kind=DisplacementType.FOAM, cb=(0.0, 0.0, 0.1)),
            )
        )
        r = compute(config, FRESH)
        found = {(n.code, n.subject) for n in r.notices}
        assert ("trapped_air", "aire") in found
        assert ("cb_defaults_to_cg", "carcasa") in found
        assert ("cb_defaults_to_cg", "espuma") not in found

    def test_not_installed_components_are_excluded(self) -> None:
        base = make_component("base", mass_kg=1.0, volume_m3=0.002)
        removed = make_component("retirado", mass_kg=5.0, installed=False)
        r = compute(RovConfiguration((base, removed)), FRESH)
        assert r.total_mass_kg == pytest.approx(1.0)
        assert "components_not_installed" in {n.code for n in r.notices}

    def test_unusual_water_density(self) -> None:
        config = RovConfiguration((make_component(),))
        assert "unusual_water_density" in codes(config, Environment(1.025))
        assert "unusual_water_density" not in codes(config, Environment(1025.0))


class TestInputValidation:
    def test_no_installed_components(self) -> None:
        with pytest.raises(InputError):
            compute(RovConfiguration((make_component(installed=False),)), FRESH)

    def test_zero_volume(self) -> None:
        with pytest.raises(InputError):
            compute(RovConfiguration((make_component(volume_m3=0.0),)), FRESH)

    @pytest.mark.parametrize(
        "kwargs",
        [{"mass_kg": -1.0}, {"volume_m3": math.nan}, {"quantity": 0}, {"name": " "}],
    )
    def test_invalid_component(self, kwargs: dict[str, object]) -> None:
        with pytest.raises(InputError):
            make_component(**kwargs)  # type: ignore[arg-type]

    def test_invalid_environment(self) -> None:
        with pytest.raises(InputError):
            Environment(water_density_kg_m3=0.0)


class TestHash:
    def test_hash_ignores_component_order_and_names_of_config(self) -> None:
        a = make_component("a", cg=(0.1, 0, 0))
        b = make_component("b", cg=(-0.1, 0, 0))
        h1 = input_hash(RovConfiguration((a, b), name="uno"), FRESH)
        h2 = input_hash(RovConfiguration((b, a), name="dos"), FRESH)
        assert h1 == h2

    def test_hash_changes_with_any_input(self) -> None:
        a = make_component("a")
        base = input_hash(RovConfiguration((a,)), FRESH)
        assert base != input_hash(RovConfiguration((make_component("a", mass_kg=1.001),)), FRESH)
        assert base != input_hash(RovConfiguration((a,)), Environment(1000.1))
