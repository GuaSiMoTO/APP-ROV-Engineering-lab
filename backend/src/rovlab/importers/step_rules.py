"""Reglas que dan significado físico a un ensamblaje STEP.

El STEP aporta forma, volumen y posición; las reglas aportan lo que el CAD no sabe:
tipo de desplazamiento, material (densidad) o masa real, y si el volumen que empuja es
el de material (`geometria`) o el encerrado por la superficie exterior (`envolvente`).

Fichero CSV (separador `;` o `,`), columnas:
    patron            comodines * y ?, sin distinguir mayúsculas. Se compara con el nombre
                      del componente ('CHT200 thruster'), con su id ('CHT200 thruster #2')
                      o con la ruta de una pieza dentro de un subconjunto ('POD/Part6').
    tipo              solido, estanco, inundado, espuma, lastre, cable, aire_atrapado o
                      excluir. Necesario en la regla de cada componente.
    volumen           geometria (por defecto) o envolvente.
    masa [kg]         masa real de cada instancia (del componente o de la pieza).
    densidad [kg/m3]  masa = densidad × volumen de material.
    fuente_masa       obligatoria con masa; con densidad, 'estimado' si se omite.
    grupo, notas      texto libre.

Resolución (la primera regla que encaja gana, en el orden del fichero):
1. Regla del componente: primera con `tipo` cuyo patrón encaja con su nombre o id.
2. Masa: si esa regla da `masa`, es la del componente (CG = centroide geométrico). Si no,
   cada pieza toma la primera regla que encaje con su ruta y tenga masa, densidad o
   tipo=excluir; si ninguna, la densidad de la regla del componente.
3. Volumen: suma de piezas o envolvente. Un componente cuyo centroide cae dentro de la
   envolvente de otro no aporta volumen (ya está contado): solo su masa.
"""

from __future__ import annotations

import contextlib
import csv
import io
import math
from dataclasses import dataclass, field
from enum import StrEnum
from fnmatch import fnmatchcase
from pathlib import Path

from rovlab.cad.frames import AxesMap, to_rov
from rovlab.cad.model import CadComponent, CadModel, CadPart, Envelope, volume_weighted_centroid
from rovlab.importers.csv_import import (
    HEADER_RE,
    SOURCE_VALUES,
    TYPE_VALUES,
    IssueLevel,
    detect_delimiter,
    normalize_token,
)
from rovlab.physics import DisplacementType, Source, Vec3
from rovlab.units import Quantity, UnitError, factor, parse_number

EXCLUDE = "excluir"


class VolumeMode(StrEnum):
    GEOMETRY = "geometria"
    ENVELOPE = "envolvente"


# Peor fuente primero en el orden de confianza (para combinar piezas).
_SOURCE_RANK = [
    Source.MEASURED,
    Source.CAD,
    Source.SOLIDWORKS,
    Source.OPENSCAD,
    Source.MANUFACTURER,
    Source.ESTIMATED,
]

TYPE_LABEL_ES = {
    DisplacementType.SOLID: "solido",
    DisplacementType.WATERTIGHT: "estanco",
    DisplacementType.FLOODED: "inundado",
    DisplacementType.FOAM: "espuma",
    DisplacementType.BALLAST: "lastre",
    DisplacementType.CABLE: "cable",
    DisplacementType.TRAPPED_AIR: "aire_atrapado",
}
SOURCE_LABEL_ES = {
    Source.MEASURED: "medido",
    Source.CAD: "cad",
    Source.SOLIDWORKS: "solidworks",
    Source.OPENSCAD: "openscad",
    Source.MANUFACTURER: "fabricante",
    Source.ESTIMATED: "estimado",
}

RULE_COLUMNS: dict[str, Quantity | None] = {
    "patron": None,
    "tipo": None,
    "volumen": None,
    "masa": Quantity.MASS,
    "densidad": Quantity.DENSITY,
    "fuente_masa": None,
    "grupo": None,
    "notas": None,
}
RULES_HEADER = [
    "patron",
    "tipo",
    "volumen",
    "masa [kg]",
    "densidad [kg/m3]",
    "fuente_masa",
    "grupo",
    "notas",
]


@dataclass(frozen=True, slots=True)
class Issue:
    level: IssueLevel
    message: str

    def __str__(self) -> str:
        return self.message


@dataclass(frozen=True, slots=True)
class Rule:
    line: int
    pattern: str
    kind: DisplacementType | str | None  # str solo para EXCLUDE
    volume_mode: VolumeMode | None
    mass_kg: float | None
    density_kg_m3: float | None
    mass_source: Source | None
    group: str = ""
    notes: str = ""

    def matches(self, *texts: str) -> bool:
        pattern = self.pattern.lower()
        return any(fnmatchcase(t.lower(), pattern) for t in texts)

    @property
    def gives_mass(self) -> bool:
        return self.mass_kg is not None or self.density_kg_m3 is not None


@dataclass(slots=True)
class RuleSet:
    rules: list[Rule]
    issues: list[Issue] = field(default_factory=lambda: list[Issue]())

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.level is IssueLevel.ERROR]


def parse_rules(text: str) -> RuleSet:
    out = RuleSet(rules=[])
    reader = csv.reader(io.StringIO(text), delimiter=detect_delimiter(text))
    header = next(reader, None)
    if header is None:
        out.issues.append(Issue(IssueLevel.ERROR, "El fichero de reglas está vacío"))
        return out
    columns: dict[str, tuple[int, float | None]] = {}
    for index, raw in enumerate(header):
        match = HEADER_RE.match(raw) if raw.strip() else None
        if match is None:
            continue
        key = normalize_token(match["name"])
        if key not in RULE_COLUMNS:
            out.issues.append(Issue(IssueLevel.WARNING, f"Columna desconocida '{raw}': se ignora"))
            continue
        quantity = RULE_COLUMNS[key]
        si: float | None = None
        if quantity is not None:
            unit = match["unit"]
            if not unit:
                out.issues.append(
                    Issue(IssueLevel.ERROR, f"La columna '{raw}' necesita unidad entre corchetes")
                )
                continue
            try:
                si = factor(quantity, unit)
            except UnitError as exc:
                out.issues.append(Issue(IssueLevel.ERROR, f"'{raw}': {exc}"))
                continue
        columns[key] = (index, si)
    if "patron" not in columns:
        out.issues.append(Issue(IssueLevel.ERROR, "Falta la columna 'patron'"))
    if out.errors:
        return out

    for cells in reader:
        line = reader.line_num
        values = {
            key: cells[index].strip() if index < len(cells) else ""
            for key, (index, _) in columns.items()
        }
        pattern = values.get("patron", "")
        if not pattern or pattern.startswith("#"):
            continue
        try:
            out.rules.append(_parse_rule(line, values, columns))
        except ValueError as exc:
            out.issues.append(Issue(IssueLevel.ERROR, f"reglas, línea {line}: {exc}"))
    return out


def _parse_rule(
    line: int, values: dict[str, str], columns: dict[str, tuple[int, float | None]]
) -> Rule:
    def get(key: str) -> str:
        return values.get(key, "")

    def number(key: str) -> float | None:
        text = get(key)
        if not text:
            return None
        value = parse_number(text)
        si = columns[key][1]
        return value * si if si is not None else value

    kind_text = normalize_token(get("tipo"))
    kind: DisplacementType | str | None = None
    if kind_text:
        if kind_text == EXCLUDE:
            kind = EXCLUDE
        else:
            found = TYPE_VALUES.get(kind_text)
            if found is None or not isinstance(found, DisplacementType):
                raise ValueError(f"tipo '{get('tipo')}' no válido")
            kind = found

    mode_text = normalize_token(get("volumen"))
    mode: VolumeMode | None = None
    if mode_text:
        try:
            mode = VolumeMode(mode_text)
        except ValueError:
            raise ValueError(
                f"volumen '{get('volumen')}' no válido (geometria, envolvente)"
            ) from None

    mass = number("masa")
    density = number("densidad")
    if mass is not None and density is not None:
        raise ValueError("indica masa o densidad, no las dos")
    if (mass is not None and mass < 0) or (density is not None and density <= 0):
        raise ValueError("masa y densidad deben ser positivas")
    source_text = get("fuente_masa")
    source: Source | None = None
    if source_text:
        source = SOURCE_VALUES.get(normalize_token(source_text))
        if source is None:
            raise ValueError(f"fuente_masa '{source_text}' no válida")
    if mass is not None and source is None:
        raise ValueError("una masa fija necesita fuente_masa (medido, fabricante...)")
    return Rule(
        line=line,
        pattern=get("patron"),
        kind=kind,
        volume_mode=mode,
        mass_kg=mass,
        density_kg_m3=density,
        mass_source=source,
        group=get("grupo"),
        notes=get("notas"),
    )


def load_rules(path: Path) -> RuleSet:
    from rovlab.importers.csv_import import read_text

    return parse_rules(read_text(path))


# --- resolución ----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ResolvedComponent:
    name: str
    group: str
    kind: DisplacementType
    mass_kg: float
    mass_source: Source
    volume_m3: float
    volume_source: Source
    cg_m: Vec3  # marco del ROV
    cb_m: Vec3  # marco del ROV
    notes: str
    # De dónde sale su forma (flotación en superficie): el componente del STEP y, o bien su
    # envolvente, o bien el material de esas piezas. Sin `cad_id` no tiene forma (volumen 0).
    cad_id: str = ""
    shape_envelope: bool = False
    shape_parts: tuple[str, ...] = ()


@dataclass(slots=True)
class Resolution:
    components: list[ResolvedComponent] = field(default_factory=lambda: list[ResolvedComponent]())
    excluded: list[str] = field(default_factory=lambda: list[str]())
    issues: list[Issue] = field(default_factory=lambda: list[Issue]())

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.level is IssueLevel.ERROR]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if i.level is IssueLevel.WARNING]


def component_rule(rules: list[Rule], component: CadComponent) -> Rule | None:
    for rule in rules:
        if rule.kind is not None and rule.matches(component.name, component.id):
            return rule
    return None


def envelope_components(model: CadModel, rules: list[Rule]) -> list[str]:
    """Ids de los componentes cuyo volumen se calcula como envolvente."""
    out: list[str] = []
    for comp in model.components:
        rule = component_rule(rules, comp)
        if rule is not None and rule.kind != EXCLUDE and rule.volume_mode is VolumeMode.ENVELOPE:
            out.append(comp.id)
    return out


def _worst(sources: list[Source]) -> Source:
    return max(sources, key=_SOURCE_RANK.index)


def resolve(
    model: CadModel,
    rules: list[Rule],
    envelopes: dict[str, Envelope],
    axes: AxesMap,
    origin_cad_m: Vec3 = (0.0, 0.0, 0.0),
) -> Resolution:
    res = Resolution()
    contained_in: dict[str, str] = {}
    for env in envelopes.values():
        for inner in env.contains:
            contained_in.setdefault(inner, env.component_id)

    for comp in model.components:
        rule = component_rule(rules, comp)
        if rule is None:
            res.issues.append(
                Issue(IssueLevel.ERROR, f"'{comp.id}': ninguna regla con tipo encaja con él")
            )
            continue
        if rule.kind == EXCLUDE:
            res.excluded.append(comp.id)
            continue
        assert isinstance(rule.kind, DisplacementType)
        try:
            resolved = _resolve_component(
                comp, rule, rule.kind, rules, envelopes, contained_in, axes, origin_cad_m, res
            )
        except _ResolveError as exc:
            res.issues.append(Issue(IssueLevel.ERROR, f"'{comp.id}': {exc}"))
            continue
        res.components.append(resolved)
    return res


class _ResolveError(Exception):
    pass


def _resolve_component(
    comp: CadComponent,
    rule: Rule,
    kind: DisplacementType,
    rules: list[Rule],
    envelopes: dict[str, Envelope],
    contained_in: dict[str, str],
    axes: AxesMap,
    origin: Vec3,
    res: Resolution,
) -> ResolvedComponent:
    notes: list[str] = []
    parts = list(comp.parts)

    # --- masa y CG ---
    if rule.mass_kg is not None:
        assert rule.mass_source is not None
        mass = rule.mass_kg
        mass_source = rule.mass_source
        cg_cad = volume_weighted_centroid(parts)
        notes.append("masa por instancia; CG en el centroide geométrico")
    else:
        kept: list[tuple[CadPart, float, Source]] = []
        missing: list[str] = []
        used_rules: set[Rule] = set()
        for part in parts:
            own_rule = part_rule(rules, part)
            if own_rule is not None and own_rule.kind == EXCLUDE:
                notes.append(f"pieza excluida: {part.path.split('/')[-1]}")
                continue
            source_rule = own_rule or (rule if rule.density_kg_m3 is not None else None)
            if source_rule is None:
                missing.append(part.path)
                continue
            used_rules.add(source_rule)
            if source_rule.mass_kg is not None:
                assert source_rule.mass_source is not None
                kept.append((part, source_rule.mass_kg, source_rule.mass_source))
            else:
                assert source_rule.density_kg_m3 is not None
                kept.append(
                    (
                        part,
                        source_rule.density_kg_m3 * part.volume_m3,
                        source_rule.mass_source or Source.ESTIMATED,
                    )
                )
        if missing:
            shown = ", ".join(missing[:6]) + (" ..." if len(missing) > 6 else "")
            raise _ResolveError(f"sin masa ni densidad para {len(missing)} pieza(s): {shown}")
        mass = math.fsum(m for _, m, _ in kept)
        if mass <= 0:
            raise _ResolveError("la masa resultante es cero")
        mass_source = _worst([s for _, _, s in kept])
        cg_cad = (
            math.fsum(m * p.centroid_m[0] for p, m, _ in kept) / mass,
            math.fsum(m * p.centroid_m[1] for p, m, _ in kept) / mass,
            math.fsum(m * p.centroid_m[2] for p, m, _ in kept) / mass,
        )
        parts = [p for p, _, _ in kept]
        densities = {r.density_kg_m3 for r in used_rules if r.density_kg_m3 is not None}
        if len(densities) == 1 and len(used_rules) == 1:
            notes.append(f"masa = {densities.pop():g} kg/m³ × volumen")

    # --- volumen y CB ---
    mode = rule.volume_mode or VolumeMode.GEOMETRY
    cad_id = comp.id
    if comp.id in contained_in:
        cad_id = ""
        volume = 0.0
        cb_cad = cg_cad
        notes.append(
            f"dentro de la envolvente de '{contained_in[comp.id]}': su volumen ya está contado"
        )
    elif mode is VolumeMode.ENVELOPE:
        env = envelopes.get(comp.id)
        if env is None:
            raise _ResolveError("falta calcular su envolvente")
        volume, cb_cad = env.volume_m3, env.centroid_m
        notes.append(
            f"volumen envolvente (voxel {env.voxel_m * 1000:g} mm); "
            f"material {_dec(comp.volume_m3 * 1000, 3)} L"
        )
    else:
        volume = math.fsum(p.volume_m3 for p in parts)
        cb_cad = volume_weighted_centroid(parts)
        if kind is DisplacementType.WATERTIGHT and comp.is_assembly:
            res.issues.append(
                Issue(
                    IssueLevel.WARNING,
                    f"'{comp.id}' es estanco y su volumen es solo el del material; si encierra "
                    "aire, usa volumen = envolvente",
                )
            )

    if comp.is_assembly:
        notes.append(f"{len(comp.parts)} piezas")
    if rule.notes:
        notes.append(rule.notes)
    return ResolvedComponent(
        name=comp.id,
        group=rule.group,
        kind=kind,
        mass_kg=mass,
        mass_source=mass_source,
        volume_m3=volume,
        volume_source=Source.CAD,
        cg_m=to_rov(cg_cad, axes, origin),
        cb_m=to_rov(cb_cad, axes, origin),
        notes="; ".join(notes),
        cad_id=cad_id if volume > 0 else "",
        shape_envelope=mode is VolumeMode.ENVELOPE,
        shape_parts=tuple(p.path for p in parts),
    )


def part_rule(rules: list[Rule], part: CadPart) -> Rule | None:
    """Primera regla que da la masa de una pieza (o la excluye)."""
    return next(
        (r for r in rules if (r.gives_mass or r.kind == EXCLUDE) and r.matches(part.path)), None
    )


# --- ficheros de salida ------------------------------------------------------------


def _dec(value: float, decimals: int) -> str:
    if round(value, decimals) == 0:
        value = 0.0
    return f"{value:.{decimals}f}".replace(".", ",")


def components_csv_text(components: list[ResolvedComponent]) -> str:
    """CSV de componentes en el formato de la plantilla (lo lee `rovlab calc`)."""
    from rovlab.importers.template import TEMPLATE_HEADER

    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(TEMPLATE_HEADER)
    for c in components:
        row = {
            "nombre": c.name,
            "grupo": c.group,
            "tipo": TYPE_LABEL_ES[c.kind],
            "cantidad": "1",
            "masa [kg]": _dec(c.mass_kg, 4),
            "fuente_masa": SOURCE_LABEL_ES[c.mass_source],
            "volumen [L]": _dec(c.volume_m3 * 1000, 4),
            "fuente_volumen": SOURCE_LABEL_ES[c.volume_source],
            "cg_x [mm]": _dec(c.cg_m[0] * 1000, 1),
            "cg_y [mm]": _dec(c.cg_m[1] * 1000, 1),
            "cg_z [mm]": _dec(c.cg_m[2] * 1000, 1),
            "cb_x [mm]": _dec(c.cb_m[0] * 1000, 1),
            "cb_y [mm]": _dec(c.cb_m[1] * 1000, 1),
            "cb_z [mm]": _dec(c.cb_m[2] * 1000, 1),
            "fuente_posicion": "cad",
            "instalado": "sí",
            "notas": c.notes,
        }
        writer.writerow([row.get(col, "") for col in TEMPLATE_HEADER])
    return buffer.getvalue()


def rules_template_text(model: CadModel) -> str:
    """Plantilla de reglas con una fila por componente distinto y por pieza de subconjunto."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(RULES_HEADER)
    instructions = [
        "# Una fila por componente (o patrón con * y ?). La primera regla que encaja gana.",
        "# tipo: solido, estanco, inundado, espuma, lastre, cable, aire_atrapado, excluir. "
        "volumen: geometria (material) o envolvente (encierra aire: carcasas estancas).",
        "# Masa: 'masa' real por instancia (con fuente_masa) o 'densidad' del material. En un "
        "subconjunto sin masa propia, cada pieza usa su fila 'Conjunto/Pieza' o la densidad "
        "del conjunto.",
    ]
    for text in instructions:
        writer.writerow([text])
    seen: set[str] = set()
    for comp in model.components:
        if comp.name in seen:
            continue
        seen.add(comp.name)
        same = [c for c in model.components if c.name == comp.name]
        info = f"{len(same)} instancia(s); {_dec(comp.volume_m3 * 1000, 3)} L de material" + (
            f"; subconjunto de {len(comp.parts)} piezas" if comp.is_assembly else ""
        )
        writer.writerow([comp.name, "", "", "", "", "", "", info])
        if comp.is_assembly:
            part_seen: set[str] = set()
            for part in comp.parts:
                if part.path in part_seen:
                    continue
                part_seen.add(part.path)
                count = sum(1 for p in comp.parts if p.path == part.path)
                writer.writerow(
                    [
                        part.path,
                        "",
                        "",
                        "",
                        "",
                        "",
                        "",
                        f"pieza ×{count}; {_dec(part.volume_m3 * 1e6, 2)} cm³ c/u",
                    ]
                )
    return buffer.getvalue()


# --- reglas como filas (tabla de la web) ------------------------------------------------------

RULE_KEYS = ("patron", "tipo", "volumen", "masa", "densidad", "fuente_masa", "grupo", "notas")


def rules_rows_from_text(text: str) -> tuple[list[dict[str, str]], list[Issue]]:
    """Filas de un fichero de reglas, con la masa en kg y la densidad en kg/m³.

    Las líneas de comentario (las que empiezan por #) se conservan como filas con el texto
    en `patron`. Los problemas de formato van en la lista de avisos; las filas se validan
    después con `parse_rules(rules_text_from_rows(filas))`.
    """
    issues: list[Issue] = []
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff")), delimiter=detect_delimiter(text))
    header = next(reader, None)
    if header is None:
        return [], [Issue(IssueLevel.ERROR, "El fichero de reglas está vacío")]
    columns: dict[str, tuple[int, float]] = {}
    for index, raw in enumerate(header):
        match = HEADER_RE.match(raw) if raw.strip() else None
        if match is None:
            continue
        key = normalize_token(match["name"])
        if key not in RULE_COLUMNS:
            issues.append(Issue(IssueLevel.WARNING, f"Columna desconocida '{raw}': se ignora"))
            continue
        quantity = RULE_COLUMNS[key]
        scale = 1.0
        if quantity is not None:
            try:
                scale = factor(quantity, match["unit"] or "")
            except UnitError as exc:
                issues.append(Issue(IssueLevel.ERROR, f"'{raw}': {exc}"))
                continue
        columns[key] = (index, scale)
    if "patron" not in columns:
        return [], [*issues, Issue(IssueLevel.ERROR, "Falta la columna 'patron'")]
    rows: list[dict[str, str]] = []
    for cells in reader:
        if not any(c.strip() for c in cells):
            continue
        values = {
            key: cells[index].strip() if index < len(cells) else ""
            for key, (index, _) in columns.items()
        }
        first = cells[0].strip() if cells else ""
        if first.startswith("#") or values.get("patron", "").startswith("#"):
            rows.append({k: "" for k in RULE_KEYS} | {"patron": first or values["patron"]})
            continue
        row = {k: values.get(k, "") for k in RULE_KEYS}
        for key in ("masa", "densidad"):
            scale = columns.get(key, (0, 1.0))[1]
            if row[key] and scale != 1.0:
                # Si no es un número se queda como está: parse_rules dará el error.
                with contextlib.suppress(ValueError):
                    row[key] = _dec(parse_number(row[key]) * scale, 6).rstrip("0").rstrip(",")
        rows.append(row)
    return rows, issues


def rules_text_from_rows(rows: list[dict[str, str]]) -> str:
    """CSV de reglas (el de `rovlab importar-step --reglas`) a partir de las filas."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(RULES_HEADER)
    for row in rows:
        pattern = row.get("patron", "").strip()
        if pattern.startswith("#"):
            writer.writerow([pattern])
        else:
            writer.writerow([row.get(k, "").strip() for k in RULE_KEYS])
    return buffer.getvalue()


def rules_template_rows(model: CadModel) -> list[dict[str, str]]:
    rows, _ = rules_rows_from_text(rules_template_text(model))
    return rows


def missing_rule_rows(model: CadModel, rules: list[Rule]) -> list[dict[str, str]]:
    """Filas para lo que aún no tiene regla: los componentes sin tipo y, en los subconjuntos
    cuya regla no da masa ni densidad, las piezas sin masa."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    empty = {k: "" for k in RULE_KEYS}
    for comp in model.components:
        rule = component_rule(rules, comp)
        if rule is None:
            if comp.name not in seen:
                seen.add(comp.name)
                info = f"{_dec(comp.volume_m3 * 1000, 3)} L de material" + (
                    f"; subconjunto de {len(comp.parts)} piezas" if comp.is_assembly else ""
                )
                out.append(empty | {"patron": comp.name, "notas": info})
            continue
        if rule.kind == EXCLUDE or rule.gives_mass or not comp.is_assembly:
            continue
        for part in comp.parts:
            if part.path in seen or part_rule(rules, part) is not None:
                continue
            seen.add(part.path)
            out.append(
                empty
                | {"patron": part.path, "notas": f"pieza; {_dec(part.volume_m3 * 1e6, 2)} cm³"}
            )
    return out


def write_text_for_excel(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8-sig", newline="")
