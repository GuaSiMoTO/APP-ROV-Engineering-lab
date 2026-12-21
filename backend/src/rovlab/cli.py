"""Línea de comandos: `rovlab calc componentes.csv --agua mar`, `rovlab plantilla`."""

from __future__ import annotations

import argparse
import dataclasses
import io
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from rovlab.domain.quality import check_data_quality
from rovlab.importers.csv_import import ImportIssue, import_csv
from rovlab.importers.template import write_template
from rovlab.physics import (
    ENGINE_VERSION,
    STANDARD_GRAVITY,
    Environment,
    HydrostaticResult,
    InputError,
    Notice,
    Severity,
    compute,
)
from rovlab.units import parse_number

WATER_PRESETS = {
    "dulce": ("agua dulce (20 °C)", 998.2),
    "mar": ("agua de mar (estándar)", 1025.0),
}
# Por debajo de este ángulo se considera nivelado al redactar el texto.
LEVEL_THRESHOLD_DEG = 0.05

EXIT_OK = 0
EXIT_INPUT_ERROR = 1


# --- formato ---------------------------------------------------------------------


def num(value: float, decimals: int = 2, *, sign: bool = False) -> str:
    """Número con coma decimal, sin '-0,00'."""
    if round(value, decimals) == 0:
        value = 0.0
    text = f"{value:+.{decimals}f}" if sign else f"{value:.{decimals}f}"
    return text.replace(".", ",")


SEVERITY_LABEL = {
    Severity.CRITICAL: "CRÍTICO",
    Severity.WARNING: "AVISO",
    Severity.INFO: "INFO",
}


def _row(label: str, value: str, width: int = 24) -> str:
    return f"  {label.ljust(width, '.')} {value}"


def format_report(
    result: HydrostaticResult,
    *,
    config_name: str,
    n_components: int,
    n_loads: int,
    import_issues: Sequence[ImportIssue],
    quality: Sequence[Notice],
    top: int,
) -> str:
    env = result.environment
    lines: list[str] = []
    add = lines.append

    add(f"ROV Engineering Lab · motor {result.engine_version}")
    add(f"Configuración: {config_name}  ({n_components} componentes, {n_loads} cargas externas)")
    env_name = f"{env.name}: " if env.name else ""
    add(
        f"Agua: {env_name}ρ = {num(env.water_density_kg_m3, 1)} kg/m³ · "
        f"g = {num(env.gravity_m_s2, 5)} m/s²"
    )
    add(f"Huella de entradas: {result.input_hash[:12]}")
    add("")

    add("BALANCE")
    add(_row("Masa total", f"{num(result.total_mass_kg, 3)} kg"))
    add(_row("Volumen desplazado", f"{num(result.displaced_volume_m3 * 1000, 3)} L"))
    add(_row("Empuje", f"{num(result.buoyancy_n, 2)} N"))
    add(_row("Peso", f"{num(result.weight_n, 2)} N"))
    if n_loads:
        add(_row("Cargas externas", f"{num(result.external_force_n, 2, sign=True)} N"))
    if result.net_force_n > 0:
        state = "flota"
    elif result.net_force_n < 0:
        state = "se hunde"
    else:
        state = "neutro"
    add(
        _row(
            "Flotabilidad neta",
            f"{num(result.net_buoyancy_kg, 3, sign=True)} kg  "
            f"({num(result.net_force_n, 2, sign=True)} N)  -> {state}",
        )
    )
    add("")

    add("CENTROS  [mm · X proa, Y babor, Z arriba]")
    add(f"  {'':8}{'X':>10}{'Y':>10}{'Z':>10}")
    for label, vec in (("CG", result.cg_m), ("CB", result.cb_m), ("CB-CG", result.cb_minus_cg_m)):
        add(f"  {label:8}" + "".join(f"{num(v * 1000, 1, sign=True):>10}" for v in vec))
    add(f"  BG = {num(result.bg_m * 1000, 1)} mm")
    add("")

    add("ACTITUD EN REPOSO (totalmente sumergido)")
    att = result.attitude
    if att is None:
        add("  No determinada: ver avisos.")
    else:
        pitch = att.bow_up_deg
        if abs(pitch) < LEVEL_THRESHOLD_DEG:
            add("  Nivelado en cabeceo")
        elif pitch > 0:
            add(f"  Proa ARRIBA {num(pitch, 1)}°  (la popa cae)")
        else:
            add(f"  Proa ABAJO {num(-pitch, 1)}°  (la proa cae)")
        heel = att.heel_starboard_deg
        if abs(heel) < LEVEL_THRESHOLD_DEG:
            add("  Sin escora")
        else:
            side = "estribor" if heel > 0 else "babor"
            add(f"  Escora a {side} {num(abs(heel), 1)}°")
    k = result.righting_stiffness_nm_per_rad
    if k is not None:
        add(f"  Rigidez restauradora K = {num(k, 2)} N·m/rad")
    add("")

    add("QUÉ MUEVE EL TRIMADO  (momentos respecto al CG con el ROV nivelado)")
    add("  cabeceo + levanta la proa · escora + hacia estribor")
    contributions = sorted(result.contributions, key=lambda c: abs(c.pitch_moment_nm), reverse=True)
    name_w = max([len("componente"), *(len(c.name) for c in contributions[:top])])
    name_w = min(name_w, 34)
    add(f"  {'componente'.ljust(name_w)}  {'flot. neta':>11}  {'cabeceo':>11}  {'escora':>11}")
    for c in contributions[:top]:
        add(
            f"  {c.name[:name_w].ljust(name_w)}  "
            f"{num(c.net_buoyancy_kg, 3, sign=True):>8} kg  "
            f"{num(c.pitch_moment_nm, 3, sign=True):>7} N·m  "
            f"{num(c.heel_moment_nm, 3, sign=True):>7} N·m"
        )
    rest = contributions[top:]
    if rest:
        add(
            f"  {f'(otros {len(rest)})'.ljust(name_w)}  "
            f"{num(sum(c.net_buoyancy_kg for c in rest), 3, sign=True):>8} kg  "
            f"{num(sum(c.pitch_moment_nm for c in rest), 3, sign=True):>7} N·m  "
            f"{num(sum(c.heel_moment_nm for c in rest), 3, sign=True):>7} N·m"
        )
    add(
        f"  {'TOTAL'.ljust(name_w)}  "
        f"{num(sum(c.net_buoyancy_kg for c in contributions), 3, sign=True):>8} kg  "
        f"{num(sum(c.pitch_moment_nm for c in contributions), 3, sign=True):>7} N·m  "
        f"{num(sum(c.heel_moment_nm for c in contributions), 3, sign=True):>7} N·m"
    )

    notices = [*result.notices, *quality]
    if notices or import_issues:
        add("")
        add("AVISOS")
        for issue in import_issues:
            add(f"  [IMPORT] {issue}")
        for severity, message, subjects in group_notices(notices):
            prefix = f"{', '.join(subjects)}: " if subjects else ""
            add(f"  [{SEVERITY_LABEL[severity]}] {prefix}{message}")
    return "\n".join(lines)


def group_notices(notices: Sequence[Notice]) -> list[tuple[Severity, str, list[str]]]:
    """Agrupa avisos idénticos de varios componentes en una sola línea, por gravedad."""
    order = {Severity.CRITICAL: 0, Severity.WARNING: 1, Severity.INFO: 2}
    grouped: dict[tuple[Severity, str, str], list[str]] = {}
    for n in notices:
        subjects = grouped.setdefault((n.severity, n.code, n.message), [])
        if n.subject:
            subjects.append(n.subject)
    items = sorted(grouped.items(), key=lambda item: order[item[0][0]])
    return [(severity, message, subjects) for (severity, _, message), subjects in items]


def result_to_dict(
    result: HydrostaticResult,
    import_issues: Sequence[ImportIssue],
    quality: Sequence[Notice],
) -> dict[str, Any]:
    data = dataclasses.asdict(result)
    if result.attitude is not None:
        data["attitude"]["bow_up_deg"] = result.attitude.bow_up_deg
        data["attitude"]["heel_starboard_deg"] = result.attitude.heel_starboard_deg
    data["quality_notices"] = [dataclasses.asdict(n) for n in quality]
    data["import_warnings"] = [str(i) for i in import_issues]
    return data


# --- comandos ----------------------------------------------------------------------


def _decimal(text: str) -> float:
    try:
        return parse_number(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def _cmd_calc(args: argparse.Namespace) -> int:
    path: Path = args.fichero
    if not path.is_file():
        print(f"No existe el fichero: {path}", file=sys.stderr)
        return EXIT_INPUT_ERROR

    imported = import_csv(path)
    if imported.errors or imported.config is None:
        print(f"No se puede calcular: el fichero {path.name} tiene errores.", file=sys.stderr)
        for issue in imported.issues:
            print(f"  [{issue.level.value.upper()}] {issue}", file=sys.stderr)
        return EXIT_INPUT_ERROR
    config = imported.config

    if args.agua:
        env_name, rho = WATER_PRESETS[args.agua]
    else:
        env_name, rho = "", args.rho
    bg_min_m = args.bg_min / 1000 if args.bg_min is not None else None
    try:
        environment = Environment(water_density_kg_m3=rho, gravity_m_s2=args.g, name=env_name)
        result = compute(config, environment, bg_min_m=bg_min_m)
    except InputError as exc:
        print(f"No se puede calcular: {exc}", file=sys.stderr)
        return EXIT_INPUT_ERROR

    quality = check_data_quality(config)
    if args.json:
        payload = result_to_dict(result, imported.warnings, quality)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(
            format_report(
                result,
                config_name=config.name or path.name,
                n_components=len(config.components),
                n_loads=len(config.external_loads),
                import_issues=imported.warnings,
                quality=quality,
                top=args.top,
            )
        )
    return EXIT_OK


def _cmd_template(args: argparse.Namespace) -> int:
    dest: Path = args.destino
    if dest.exists() and not args.forzar:
        print(f"{dest} ya existe; usa --forzar para sobrescribirlo.", file=sys.stderr)
        return EXIT_INPUT_ERROR
    write_template(dest)
    print(f"Plantilla creada: {dest}")
    return EXIT_OK


def _print_issues(title: str, issues: Sequence[object], stream: Any = None) -> None:
    if not issues:
        return
    out = stream or sys.stderr
    print(title, file=out)
    for issue in issues:
        print(f"  - {issue}", file=out)


def _cmd_step_rules(args: argparse.Namespace) -> int:
    from rovlab.cad.step_reader import StepError, StepSession
    from rovlab.importers.step_rules import rules_template_text, write_text_for_excel

    dest: Path = args.destino or Path(f"{args.modelo.stem}_reglas.csv")
    if dest.exists() and not args.forzar:
        print(f"{dest} ya existe; usa --forzar para sobrescribirlo.", file=sys.stderr)
        return EXIT_INPUT_ERROR
    try:
        model = StepSession(args.modelo, use_cache=not args.sin_cache).model()
    except (StepError, OSError) as exc:
        print(f"No se puede leer el STEP: {exc}", file=sys.stderr)
        return EXIT_INPUT_ERROR
    write_text_for_excel(dest, rules_template_text(model))
    print(f"Plantilla de reglas creada: {dest} ({len(model.components)} componentes)")
    return EXIT_OK


def _cmd_step_import(args: argparse.Namespace) -> int:
    from rovlab.cad.frames import AxesError, parse_axes
    from rovlab.cad.step_reader import StepError, StepSession
    from rovlab.cad.voxel import VoxelError
    from rovlab.importers.step_rules import (
        TYPE_LABEL_ES,
        components_csv_text,
        envelope_components,
        load_rules,
        resolve,
        write_text_for_excel,
    )

    try:
        axes = parse_axes(args.ejes)
    except AxesError as exc:
        print(f"--ejes: {exc}", file=sys.stderr)
        return EXIT_INPUT_ERROR
    ruleset = load_rules(args.reglas)
    if ruleset.errors:
        _print_issues("Errores en el fichero de reglas:", ruleset.errors)
        return EXIT_INPUT_ERROR
    origin = tuple(v / 1000 for v in args.origen_mm) if args.origen_mm else (0.0, 0.0, 0.0)

    session = StepSession(args.modelo, use_cache=not args.sin_cache)
    try:
        model = session.model()
        envelopes = {
            cid: session.envelope(cid, voxel_mm=args.voxel_mm, closing_mm=args.cierre_mm)
            for cid in envelope_components(model, ruleset.rules)
        }
    except (StepError, VoxelError, OSError) as exc:
        print(f"No se puede procesar el STEP: {exc}", file=sys.stderr)
        return EXIT_INPUT_ERROR

    result = resolve(model, ruleset.rules, envelopes, axes, origin)  # type: ignore[arg-type]
    _print_issues("Avisos del STEP:", list(model.warnings))
    _print_issues("Avisos:", [*ruleset.issues, *result.warnings])
    if result.errors:
        _print_issues("No se puede generar el CSV; completa las reglas:", result.errors)
        return EXIT_INPUT_ERROR

    dest: Path = args.salida or Path(f"{args.modelo.stem}_componentes.csv")
    write_text_for_excel(dest, components_csv_text(result.components))

    name_w = min(34, max(len("componente"), *(len(c.name) for c in result.components)))
    print(f"{'componente'.ljust(name_w)}  {'tipo':9} {'masa kg':>8} {'vol. L':>8}")
    for c in result.components:
        print(
            f"{c.name[:name_w].ljust(name_w)}  {TYPE_LABEL_ES[c.kind]:9} "
            f"{num(c.mass_kg, 3):>8} {num(c.volume_m3 * 1000, 3):>8}"
        )
    total_m = sum(c.mass_kg for c in result.components)
    total_v = sum(c.volume_m3 for c in result.components)
    print(f"{'TOTAL'.ljust(name_w)}  {'':9} {num(total_m, 3):>8} {num(total_v * 1000, 3):>8}")
    if result.excluded:
        print(f"Excluidos: {', '.join(result.excluded)}")
    print()
    print(f"CSV de componentes: {dest}")
    print(f'Siguiente paso:  rovlab calc "{dest}" --agua dulce')
    return EXIT_OK


def _cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from rovlab.api.main import create_app
    from rovlab.db.session import default_data_dir

    data_dir: Path = args.datos or default_data_dir()
    print(f"Datos en {data_dir.resolve()}")
    shown = "localhost" if args.host in ("0.0.0.0", "127.0.0.1") else args.host
    print(f"Abre http://{shown}:{args.puerto}")
    uvicorn.run(create_app(data_dir=data_dir), host=args.host, port=args.puerto, log_level="info")
    return EXIT_OK


def _read_password(args: argparse.Namespace) -> str:
    """Contraseña desde ROVLAB_PASSWORD (scripts) o pedida por teclado sin eco."""
    import getpass
    import os

    if password := os.environ.get("ROVLAB_PASSWORD"):
        return password
    first = getpass.getpass("Contraseña: ")
    if first != getpass.getpass("Repite la contraseña: "):
        raise ValueError("Las contraseñas no coinciden")
    return first


def _cmd_user(args: argparse.Namespace) -> int:
    """Alta de usuarios y cambio de contraseña desde el servidor (p. ej., si se olvida la del
    único administrador). Al cambiar la contraseña se cierran sus sesiones y se reactiva."""
    from sqlalchemy import select

    from rovlab.api.auth import create_user, end_sessions, normalize_username, set_password
    from rovlab.db.models import Role, User
    from rovlab.db.session import default_data_dir, engine_for_dir, init_db

    engine = engine_for_dir(args.datos or default_data_dir())
    try:
        with init_db(engine)() as session:
            if args.accion == "lista":
                for u in session.scalars(select(User).order_by(User.username)):
                    state = "activo" if u.active else "desactivado"
                    print(f"{u.username:20} {u.role:7} {state:12} {u.display_name}")
                return EXIT_OK
            name = normalize_username(args.usuario or "")
            if not name:
                print("Indica --usuario", file=sys.stderr)
                return EXIT_INPUT_ERROR
            user = session.scalar(select(User).where(User.username == name))
            # Se valida antes de pedir la contraseña por teclado
            if args.accion == "crear" and user is not None:
                print(f"Ya existe el usuario «{name}»", file=sys.stderr)
                return EXIT_INPUT_ERROR
            if args.accion == "contraseña" and user is None:
                print(f"No existe el usuario «{name}»", file=sys.stderr)
                return EXIT_INPUT_ERROR
            try:
                password = _read_password(args)
                if user is None:
                    create_user(session, name, password, Role(args.rol), args.nombre or "")
                else:
                    set_password(user, password)
                    user.active = True
                    end_sessions(session, user)
            except ValueError as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return EXIT_INPUT_ERROR
            session.commit()
            done = "creado" if args.accion == "crear" else "con contraseña nueva"
            print(f"Usuario «{name}» {done}")
            return EXIT_OK
    finally:
        engine.dispose()


def _cmd_openapi(args: argparse.Namespace) -> int:
    import json
    import tempfile

    from rovlab.api.main import create_app

    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(data_dir=Path(tmp), serve_frontend=False)
        text = json.dumps(app.openapi(), ensure_ascii=False, indent=2)
        app.state.session_factory.kw["bind"].dispose()
    if args.salida:
        args.salida.write_text(text + "\n", encoding="utf-8")
        print(f"Esquema OpenAPI escrito en {args.salida}")
    else:
        print(text)
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rovlab",
        description=f"ROV Engineering Lab - equilibrado hidrostático (motor {ENGINE_VERSION})",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    calc = sub.add_parser("calc", help="Balance hidrostático de un CSV de componentes")
    calc.add_argument("fichero", type=Path, help="CSV de componentes (ver 'rovlab plantilla')")
    water = calc.add_mutually_exclusive_group(required=True)
    water.add_argument("--rho", type=_decimal, help="densidad del agua en kg/m³ (p. ej. 1003,5)")
    water.add_argument(
        "--agua",
        choices=sorted(WATER_PRESETS),
        help="preajuste: dulce = 998,2 kg/m³ (20 °C), mar = 1025 kg/m³",
    )
    calc.add_argument(
        "--g", type=_decimal, default=STANDARD_GRAVITY, help="gravedad en m/s² (9,80665)"
    )
    calc.add_argument("--bg-min", type=_decimal, metavar="MM", help="BG mínimo exigido, en mm")
    calc.add_argument("--top", type=int, default=10, help="componentes a listar en el trimado")
    calc.add_argument("--json", action="store_true", help="salida JSON en lugar de texto")
    calc.set_defaults(handler=_cmd_calc)

    template = sub.add_parser("plantilla", help="Crea una plantilla CSV de componentes")
    template.add_argument(
        "destino", type=Path, nargs="?", default=Path("componentes.csv"), help="ruta del CSV"
    )
    template.add_argument("--forzar", action="store_true", help="sobrescribir si ya existe")
    template.set_defaults(handler=_cmd_template)

    step_rules = sub.add_parser(
        "reglas-step", help="Crea la plantilla de reglas (materiales y tipos) de un STEP"
    )
    step_rules.add_argument("modelo", type=Path, help="ensamblaje .STEP")
    step_rules.add_argument("destino", type=Path, nargs="?", help="CSV de reglas a crear")
    step_rules.add_argument("--forzar", action="store_true", help="sobrescribir si ya existe")
    step_rules.add_argument("--sin-cache", action="store_true", help="no usar la caché")
    step_rules.set_defaults(handler=_cmd_step_rules)

    step_import = sub.add_parser(
        "importar-step", help="Genera el CSV de componentes desde un STEP y sus reglas"
    )
    step_import.add_argument("modelo", type=Path, help="ensamblaje .STEP")
    step_import.add_argument("--reglas", type=Path, required=True, help="CSV de reglas")
    step_import.add_argument(
        "--ejes",
        required=True,
        help="eje del CAD que corresponde a X proa, Y babor, Z arriba del ROV (p. ej. z,x,y)",
    )
    step_import.add_argument(
        "--origen-mm",
        type=_decimal,
        nargs=3,
        metavar=("X", "Y", "Z"),
        help="origen del ROV en coordenadas del CAD, en mm (por defecto el del CAD)",
    )
    step_import.add_argument("-o", "--salida", type=Path, help="CSV de componentes a escribir")
    step_import.add_argument(
        "--voxel-mm", type=_decimal, default=1.0, help="tamaño de voxel de las envolventes (1)"
    )
    step_import.add_argument(
        "--cierre-mm",
        type=_decimal,
        default=3.0,
        help="holgura máxima que se cierra al calcular envolventes (3)",
    )
    step_import.add_argument("--sin-cache", action="store_true", help="no usar la caché")
    step_import.set_defaults(handler=_cmd_step_import)

    serve = sub.add_parser("serve", help="Arranca la aplicación web")
    serve.add_argument("--host", default="127.0.0.1", help="0.0.0.0 para abrirla a la LAN")
    serve.add_argument("--puerto", type=int, default=8080)
    serve.add_argument(
        "--datos", type=Path, help="carpeta de datos (por defecto ROVLAB_DATA_DIR o ./rovlab-data)"
    )
    serve.set_defaults(handler=_cmd_serve)

    user = sub.add_parser(
        "usuario",
        help="Gestiona cuentas desde el servidor",
        description="La contraseña se pide por teclado (o se toma de ROVLAB_PASSWORD).",
    )
    user.add_argument("accion", choices=["crear", "contraseña", "lista"])
    user.add_argument("--usuario")
    user.add_argument("--rol", choices=["admin", "editor", "viewer"], default="editor")
    user.add_argument("--nombre", help="nombre visible")
    user.add_argument("--datos", type=Path, help="carpeta de datos")
    user.set_defaults(handler=_cmd_user)

    openapi = sub.add_parser("openapi", help="Vuelca el esquema OpenAPI de la API")
    openapi.add_argument("-o", "--salida", type=Path, help="fichero JSON a escribir")
    openapi.set_defaults(handler=_cmd_openapi)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            # En la consola Python ya escribe Unicode; redirigido, se fuerza UTF-8.
            if stream.isatty():
                stream.reconfigure(errors="replace")
            else:
                stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    return int(args.handler(args))


if __name__ == "__main__":
    raise SystemExit(main())
