"""Conversión entre filas de la base de datos, esquemas de la API y el motor físico."""

from __future__ import annotations

from typing import Any

from rovlab.api import schemas
from rovlab.db.models import ComponentRow, Configuration, ExternalLoadRow
from rovlab.domain.quality import check_data_quality
from rovlab.physics import (
    Component,
    DisplacementType,
    Environment,
    ExternalLoad,
    HydrostaticResult,
    Notice,
    RovConfiguration,
    Source,
    Vec3,
    compute,
)
from rovlab.physics.depth import at_depth
from rovlab.physics.hashing import content_hash
from rovlab.physics.uncertainty import Band, UncertaintyResult

# --- fila <-> campos --------------------------------------------------------------------

_SCALAR_FIELDS = (
    "name",
    "category",
    "group",
    "installed",
    "quantity",
    "mass_kg",
    "mass_source",
    "mass_sigma_kg",
    "displacement_type",
    "volume_m3",
    "volume_source",
    "volume_sigma_m3",
    "position_source",
    "position_sigma_m",
    "notes",
    "compression",
)


def _opt_vec(x: float | None, y: float | None, z: float | None) -> Vec3 | None:
    if x is None or y is None or z is None:
        return None
    return (x, y, z)


def component_to_dict(row: ComponentRow) -> dict[str, Any]:
    """Campos de la fila en la forma del esquema (cg_m/cb_m como tuplas)."""
    data: dict[str, Any] = {f: getattr(row, f) for f in _SCALAR_FIELDS}
    data["cg_m"] = (row.cg_x_m, row.cg_y_m, row.cg_z_m)
    data["cb_m"] = _opt_vec(row.cb_x_m, row.cb_y_m, row.cb_z_m)
    data["id"] = row.id
    data["sort_order"] = row.sort_order
    data["shape_sha256"] = row.shape_sha256
    data["mesh_sha256"] = row.mesh_sha256
    return data


def apply_component_fields(row: ComponentRow, values: dict[str, Any]) -> None:
    """Escribe en la fila los campos presentes en `values` (forma del esquema)."""
    for key, value in values.items():
        if key == "cg_m":
            row.cg_x_m, row.cg_y_m, row.cg_z_m = (float(v) for v in value)
        elif key == "cb_m":
            if value is None:
                row.cb_x_m = row.cb_y_m = row.cb_z_m = None
            else:
                row.cb_x_m, row.cb_y_m, row.cb_z_m = (float(v) for v in value)
        elif key in ("mass_source", "volume_source", "position_source", "displacement_type"):
            setattr(row, key, None if value is None else str(value))
        elif key in _SCALAR_FIELDS or key in ("sort_order", "shape_sha256", "mesh_sha256"):
            setattr(row, key, value)


def load_to_dict(row: ExternalLoadRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "sort_order": row.sort_order,
        "name": row.name,
        "force_z_n": row.force_z_n,
        "point_m": (row.x_m, row.y_m, row.z_m),
        "source": row.source,
        "notes": row.notes,
    }


def apply_load_fields(row: ExternalLoadRow, values: dict[str, Any]) -> None:
    for key, value in values.items():
        if key == "point_m":
            row.x_m, row.y_m, row.z_m = (float(v) for v in value)
        elif key == "source":
            row.source = None if value is None else str(value)
        elif key in ("name", "force_z_n", "notes", "sort_order"):
            setattr(row, key, value)


# --- fila -> motor ------------------------------------------------------------------------


def to_physics_component(row: ComponentRow) -> Component:
    return Component(
        name=row.name,
        mass_kg=row.mass_kg,
        volume_m3=row.volume_m3,
        cg_m=(row.cg_x_m, row.cg_y_m, row.cg_z_m),
        cb_m=_opt_vec(row.cb_x_m, row.cb_y_m, row.cb_z_m),
        displacement_type=DisplacementType(row.displacement_type),
        mass_source=Source(row.mass_source),
        volume_source=Source(row.volume_source),
        quantity=row.quantity,
        installed=row.installed,
        group=row.group,
        category=row.category,
        position_source=Source(row.position_source) if row.position_source else None,
        mass_sigma_kg=row.mass_sigma_kg,
        volume_sigma_m3=row.volume_sigma_m3,
        position_sigma_m=row.position_sigma_m,
        compression=_curve(row.compression),
    )


def _curve(value: Any) -> tuple[tuple[float, float], ...] | None:
    if not value:
        return None
    return tuple((float(d), float(r)) for d, r in value)


def to_physics_load(row: ExternalLoadRow) -> ExternalLoad:
    return ExternalLoad(
        name=row.name,
        force_z_n=row.force_z_n,
        point_m=(row.x_m, row.y_m, row.z_m),
        source=Source(row.source) if row.source else None,
    )


def to_physics_config(config: Configuration) -> RovConfiguration:
    return RovConfiguration(
        components=tuple(to_physics_component(c) for c in config.components),
        external_loads=tuple(to_physics_load(load) for load in config.external_loads),
        name=config.name,
    )


def configuration_content_hash(config: Configuration) -> str | None:
    if not config.components:
        return None
    return content_hash(to_physics_config(config))


# --- motor -> esquemas ----------------------------------------------------------------------


def _notice(n: Notice) -> schemas.NoticeOut:
    return schemas.NoticeOut(code=n.code, severity=n.severity, message=n.message, subject=n.subject)


def result_out(
    result: HydrostaticResult,
    config: RovConfiguration,
    *,
    component_ids: list[int | None] | None = None,
    load_ids: list[int | None] | None = None,
) -> schemas.ResultOut:
    """Resultado para la API. Las contribuciones se enlazan con su componente o carga.

    El motor devuelve una contribución por componente instalado (en orden) y después una
    por carga externa, así que basta con recorrer en el mismo orden.
    """
    comp_ids = component_ids or [None] * len(config.components)
    installed_ids = [cid for c, cid in zip(config.components, comp_ids, strict=True) if c.installed]
    l_ids = load_ids or [None] * len(config.external_loads)
    link: list[tuple[int | None, int | None]] = [(cid, None) for cid in installed_ids]
    link += [(None, lid) for lid in l_ids]

    contributions = [
        schemas.ContributionOut(
            component_id=cid,
            load_id=lid,
            name=c.name,
            group=c.group,
            mass_kg=c.mass_kg,
            volume_m3=c.volume_m3,
            net_buoyancy_kg=c.net_buoyancy_kg,
            pitch_moment_nm=c.pitch_moment_nm,
            heel_moment_nm=c.heel_moment_nm,
        )
        for c, (cid, lid) in zip(result.contributions, link, strict=True)
    ]
    env = result.environment
    return schemas.ResultOut(
        engine_version=result.engine_version,
        input_hash=result.input_hash,
        environment=schemas.EnvironmentUsed(
            name=env.name,
            water_density_kg_m3=env.water_density_kg_m3,
            gravity_m_s2=env.gravity_m_s2,
        ),
        total_mass_kg=result.total_mass_kg,
        displaced_volume_m3=result.displaced_volume_m3,
        buoyancy_n=result.buoyancy_n,
        weight_n=result.weight_n,
        external_force_n=result.external_force_n,
        net_force_n=result.net_force_n,
        net_buoyancy_kg=result.net_buoyancy_kg,
        cg_m=result.cg_m,
        cb_m=result.cb_m,
        cb_minus_cg_m=result.cb_minus_cg_m,
        bg_m=result.bg_m,
        effective_offset_m=result.effective_offset_m,
        attitude=(
            schemas.AttitudeOut(
                bow_up_deg=result.attitude.bow_up_deg,
                heel_starboard_deg=result.attitude.heel_starboard_deg,
            )
            if result.attitude
            else None
        ),
        righting_stiffness_nm_per_rad=result.righting_stiffness_nm_per_rad,
        contributions=contributions,
        notices=[_notice(n) for n in result.notices],
        quality_notices=[_notice(n) for n in check_data_quality(config)],
    )


def compute_out(
    config: RovConfiguration,
    env: Environment,
    *,
    bg_min_m: float | None = None,
    component_ids: list[int | None] | None = None,
    load_ids: list[int | None] | None = None,
    depth_m: float = 0.0,
) -> schemas.ResultOut:
    """Resultado a la profundidad `depth_m` (0 = sin compresión, como hasta el incremento 5)."""
    deep, depth_notices = at_depth(config, depth_m)
    result = compute(deep, env, bg_min_m=bg_min_m)
    out = result_out(result, deep, component_ids=component_ids, load_ids=load_ids)
    out.depth_m = depth_m
    out.notices = [_notice(n) for n in depth_notices] + out.notices
    return out


def _band(b: Band) -> schemas.BandOut:
    return schemas.BandOut(nominal=b.nominal, sigma=b.sigma, p2_5=b.p2_5, p97_5=b.p97_5)


def uncertainty_out(
    u: UncertaintyResult, config: RovConfiguration, component_ids: list[int | None]
) -> schemas.UncertaintyOut:
    """Los índices de `u` se refieren a los componentes instalados, en orden."""
    installed_ids = [
        cid for c, cid in zip(config.components, component_ids, strict=True) if c.installed
    ]
    return schemas.UncertaintyOut(
        samples=u.samples,
        seed=u.seed,
        net_buoyancy_kg=_band(u.net_buoyancy_kg),
        cg_m=(_band(u.cg_m[0]), _band(u.cg_m[1]), _band(u.cg_m[2])),
        cb_m=(_band(u.cb_m[0]), _band(u.cb_m[1]), _band(u.cb_m[2])),
        bg_m=_band(u.bg_m),
        bow_up_deg=_band(u.bow_up_deg) if u.bow_up_deg else None,
        heel_starboard_deg=_band(u.heel_starboard_deg) if u.heel_starboard_deg else None,
        unstable_fraction=u.unstable_fraction,
        buoyancy_inconclusive=u.buoyancy_inconclusive,
        pitch_sign_inconclusive=u.pitch_sign_inconclusive,
        heel_sign_inconclusive=u.heel_sign_inconclusive,
        sensitivity=[
            schemas.SensitivityOut(
                component_id=installed_ids[s.component_index],
                name=s.name,
                variable=s.variable.value,  # type: ignore[arg-type]
                net_buoyancy_share=s.net_buoyancy_share,
                pitch_share=s.pitch_share,
            )
            for s in u.sensitivity
        ],
        sigmas=[
            schemas.UsedSigmaOut(
                component_id=installed_ids[i],
                name=s.name,
                mass_kg=s.mass_kg,
                volume_m3=s.volume_m3,
                position_m=s.position_m,
                mass_default=s.mass_default,
                volume_default=s.volume_default,
                position_default=s.position_default,
            )
            for i, s in enumerate(u.sigmas)
        ],
    )


def physics_to_fields(c: Component, notes: str = "") -> schemas.ComponentFields:
    return schemas.ComponentFields(
        name=c.name,
        category=c.category,
        group=c.group,
        installed=c.installed,
        quantity=c.quantity,
        mass_kg=c.mass_kg,
        mass_source=c.mass_source,
        mass_sigma_kg=c.mass_sigma_kg,
        displacement_type=c.displacement_type,
        volume_m3=c.volume_m3,
        volume_source=c.volume_source,
        volume_sigma_m3=c.volume_sigma_m3,
        cg_m=c.cg_m,
        cb_m=c.cb_m,
        position_source=c.position_source,
        position_sigma_m=c.position_sigma_m,
        compression=None if c.compression is None else [(d, r) for d, r in c.compression],
        notes=notes,
    )


def load_to_fields(load: ExternalLoad) -> schemas.ExternalLoadFields:
    return schemas.ExternalLoadFields(
        name=load.name, force_z_n=load.force_z_n, point_m=load.point_m, source=load.source
    )
