import { Button, Card, Checkbox, Group, SegmentedControl, Stack, Text, Tooltip } from "@mantine/core";
import { useLocalStorage } from "@mantine/hooks";
import { IconArrowsMove, IconCube, IconDownload } from "@tabler/icons-react";
import { Suspense, useEffect, useMemo, useState } from "react";

import type { Configuration, Result, WaterChoice } from "../api/client";
import type { ColorMode, MoveOptions, Posture } from "./RovViewer3D";
import { useAuth } from "../lib/auth";
import { levelRanking, levelWith, piecesOf, statics } from "../lib/statics";
import { fmt } from "../lib/units";
import { MovePanel } from "./MovePanel";
import { useSurface } from "./SurfaceCard";
import { modelUrl, RovViewer3D, verticalOf, ViewerBoundary, ViewerLoading, type Vec } from "./viewer3d";

/** Qué hace girar al ROV nivelado: el par del empuje (en el CB) respecto al CG. */
function torqueText(cg: number[], cb: number[], buoyancyN: number): string {
  // τ = (CB − CG) × (0, 0, B): cabeceo alrededor de Y (babor), escora alrededor de X (proa).
  const pitch = -((cb[0] ?? 0) - (cg[0] ?? 0)) * buoyancyN; // > 0: la proa baja
  const heel = ((cb[1] ?? 0) - (cg[1] ?? 0)) * buoyancyN; // > 0: escora a estribor
  const parts: string[] = [];
  if (Math.abs(pitch) >= 0.005) parts.push(`${pitch < 0 ? "levanta la proa" : "baja la proa"} ${fmt(Math.abs(pitch), 2)} N·m`);
  if (Math.abs(heel) >= 0.005) parts.push(`escora a ${heel > 0 ? "estribor" : "babor"} ${fmt(Math.abs(heel), 2)} N·m`);
  return parts.length ? `Par: ${parts.join(" · ")}` : "CG y CB en la misma vertical: no gira";
}

/** Leyenda de los mapas de color: qué significa cada extremo y el valor máximo. */
const LEGEND: Record<Exclude<ColorMode, "type">, { plus: string; minus: string; unit: string }> = {
  effect: { plus: "empuja hacia arriba", minus: "pesa", unit: "kg" },
  pitch: { plus: "levanta la proa", minus: "baja la proa", unit: "N·m" },
  heel: { plus: "escora a estribor", minus: "escora a babor", unit: "N·m" },
};

function Legend(props: { mode: Exclude<ColorMode, "type">; max: number }) {
  const l = LEGEND[props.mode];
  return (
    <div
      style={{
        position: "absolute",
        top: 8,
        right: 10,
        background: "rgba(255,255,255,0.88)",
        padding: "4px 8px",
        borderRadius: 4,
        pointerEvents: "none",
        font: "11px system-ui, sans-serif",
      }}
    >
      <div
        style={{
          height: 8,
          width: 180,
          borderRadius: 2,
          background: "linear-gradient(90deg, #e03131, #e9ecef, #1c7ed6)",
        }}
      />
      <div style={{ display: "flex", justifyContent: "space-between", gap: 12 }}>
        <span style={{ color: "#c92a2a" }}>{l.minus}</span>
        <span style={{ color: "#1864ab" }}>{l.plus}</span>
      </div>
      <div style={{ color: "#868e96", textAlign: "center" }}>
        máx. {fmt(props.max, props.mode === "effect" ? 3 : 2)} {l.unit} por pieza
      </div>
    </div>
  );
}

/** Vista 3D de la configuración: formas del STEP (o cubos), CG, CB y postura. */
export function Viewer3DCard(props: {
  config: Configuration;
  result: Result | null;
  water: WaterChoice | null;
  selectedId: number | null;
  onSelect: (id: number | null) => void;
}) {
  const { config, result } = props;
  const { canEdit } = useAuth();
  const [open, setOpen] = useLocalStorage<boolean>({ key: "rovlab.show3d", defaultValue: false });
  const [posture, setPosture] = useState<Posture>("level");
  const [colorMode, setColorMode] = useState<ColorMode>("type");
  const [showForces, setShowForces] = useLocalStorage<boolean>({ key: "rovlab.show3dForces", defaultValue: true });
  const [hovered, setHovered] = useState<{ id: number; name: string } | null>(null);
  const { surface, shaped, withVolume } = useSurface(config, open ? props.water : null);

  // Mover piezas (incremento 13): desplazamientos en m por componente. Mientras se arrastra,
  // el CG, el CB, las flechas y el mapa de calor siguen al momento; la postura «en reposo»
  // cambia al soltar, para que la pieza no gire bajo el ratón.
  const [moving, setMoving] = useState(false);
  const [shifts, setShifts] = useState<Map<number, Vec>>(() => new Map());
  const [dragging, setDragging] = useState(false);
  const [settled, setSettled] = useState<Map<number, Vec>>(shifts);
  const [snapMm, setSnapMm] = useLocalStorage<number>({ key: "rovlab.moveSnapMm", defaultValue: 5 });
  useEffect(() => {
    if (!dragging) setSettled(shifts);
  }, [dragging, shifts]);
  const base = useMemo(() => (result ? piecesOf(config, result) : null), [config, result]);
  const calc = useMemo(() => {
    if (!moving || !base || !result) return null;
    const { water_density_kg_m3: rho, gravity_m_s2: g } = result.environment;
    return {
      before: statics(base.pieces, base.loads, rho, g),
      live: statics(base.pieces, base.loads, rho, g, shifts),
      settled: statics(base.pieces, base.loads, rho, g, settled),
    };
  }, [moving, base, result, shifts, settled]);
  const setShift = (id: number, v: Vec | null) =>
    setShifts((old) => {
      const next = new Map(old);
      const rounded = v?.map((x) => Math.round(x * 10000) / 10000) as Vec | undefined;
      if (!rounded || rounded.every((x) => x === 0)) next.delete(id);
      else next.set(id, rounded);
      return next;
    });
  const rho = result?.environment.water_density_kg_m3 ?? 1000;
  const g = result?.environment.gravity_m_s2 ?? 9.80665;
  const movable = useMemo(() => new Map((base?.pieces ?? []).map((p) => [p.id, p.cg])), [base]);
  const move: MoveOptions | undefined =
    moving && base
      ? {
          movable,
          snapM: snapMm / 1000,
          onMove: setShift,
          onDragChange: setDragging,
        }
      : undefined;

  const url = modelUrl(config);
  const { effect, moments: resultMoments } = useMemo(() => {
    const rows = (result?.contributions ?? []).filter((c) => c.component_id !== null && c.component_id !== undefined);
    return {
      effect: new Map(rows.map((c) => [c.component_id!, c.net_buoyancy_kg])),
      moments: new Map(rows.map((c) => [c.component_id!, { pitch: c.pitch_moment_nm, heel: c.heel_moment_nm }])),
    };
  }, [result]);
  const moments = calc ? calc.live.moments : resultMoments;
  const scaleMax = useMemo(() => {
    if (colorMode === "type") return 0;
    const values =
      colorMode === "effect"
        ? [...effect.values()]
        : [...moments.values()].map((m) => (colorMode === "pitch" ? m.pitch : m.heel));
    return Math.max(0, ...values.map(Math.abs));
  }, [colorMode, effect, moments]);

  const settledAtt = calc?.settled.attitude;
  const att = calc
    ? settledAtt
      ? { bow_up_deg: settledAtt.bowUpDeg, heel_starboard_deg: settledAtt.heelStarboardDeg }
      : null
    : (result?.attitude ?? null);
  const cg = (calc?.live.cg ?? (result?.cg_m as Vec | undefined)) ?? null;
  const cb = (calc?.live.cb ?? (result?.cb_m as Vec | undefined)) ?? null;
  const floating = surface.data?.floats ? surface.data : null;
  let n: Vec | null = null;
  let offset: number | null = null;
  if (posture === "rest" && att) n = verticalOf(att.bow_up_deg, att.heel_starboard_deg);
  if (posture === "floating" && floating && !moving) {
    n = floating.waterplane_normal as Vec;
    offset = floating.waterplane_offset_m;
  }
  const effectivePosture: Posture = n ? posture : "level";
  const meshes = config.components.filter((c) => c.installed && c.volume_m3 > 0 && c.mesh_sha256).length;

  // Flotando, el CB de la parte sumergida está en la vertical del CG (equilibrio): a la
  // diferencia de profundidades entre ambos, a lo largo de la vertical.
  let floatingCb: Vec | null = null;
  if (floating?.cg_world_m && floating.cb_world_m && result?.cg_m && n) {
    const t = floating.cb_world_m[2] - floating.cg_world_m[2];
    floatingCb = [result.cg_m[0] + t * n[0], result.cg_m[1] + t * n[1], result.cg_m[2] + t * n[2]];
  }
  const forces =
    showForces && result
      ? { buoyancyN: result.buoyancy_n, weightN: result.weight_n, floatingCb }
      : null;

  return (
    <Card withBorder p="sm">
      <Group justify="space-between" mb={open ? "xs" : 0}>
        <Group gap="xs">
          <Text size="xs" c="dimmed" tt="uppercase" fw={600}>
            Vista 3D
          </Text>
          {open && (
            <Text size="xs" c="dimmed">
              {meshes > 0
                ? `${meshes} de ${withVolume.length} con la malla del CAD`
                : `${shaped.length} de ${withVolume.length} componentes con forma`}
              {shaped.length < withVolume.length ? " · los demás, cubos de su volumen" : ""}
            </Text>
          )}
        </Group>
        <Group gap="xs">
          {open && (
            <>
              <SegmentedControl
                size="xs"
                value={posture}
                onChange={(v) => setPosture(v as Posture)}
                data={[
                  { value: "level", label: "Nivelado" },
                  { value: "rest", label: "Sumergido en reposo", disabled: !att },
                  { value: "floating", label: "Flotando", disabled: !floating || moving },
                ]}
              />
              <SegmentedControl
                size="xs"
                value={colorMode}
                onChange={(v) => setColorMode(v as ColorMode)}
                data={[
                  { value: "type", label: "Tipo" },
                  { value: "effect", label: "Flota / pesa" },
                  { value: "pitch", label: "Cabeceo" },
                  { value: "heel", label: "Escora" },
                ]}
              />
              <Checkbox
                size="xs"
                label="Fuerzas"
                checked={showForces}
                onChange={(e) => setShowForces(e.currentTarget.checked)}
              />
              <Tooltip
                label="Arrastra piezas y mira al momento cómo cambian la actitud y el BG; se puede guardar como escenario"
                multiline
                w={260}
                withArrow
              >
                <Button
                  size="xs"
                  variant={moving ? "filled" : "default"}
                  color={moving ? "orange" : undefined}
                  leftSection={<IconArrowsMove size={14} />}
                  disabled={!result}
                  onClick={() => {
                    if (moving) setShifts(new Map());
                    else if (posture === "floating") setPosture("level");
                    setMoving(!moving);
                  }}
                >
                  {moving ? (shifts.size ? "Descartar y salir" : "Terminar") : "Mover piezas"}
                </Button>
              </Tooltip>
              <Tooltip label="Descargar el modelo (.glb) para abrirlo en otro visor" withArrow>
                <Button
                  size="xs"
                  variant="default"
                  component="a"
                  href={`${url}&download=true`}
                  leftSection={<IconDownload size={14} />}
                >
                  .glb
                </Button>
              </Tooltip>
            </>
          )}
          <Button
            size="xs"
            variant={open ? "subtle" : "light"}
            leftSection={<IconCube size={14} />}
            onClick={() => setOpen(!open)}
          >
            {open ? "Ocultar" : "Ver en 3D"}
          </Button>
        </Group>
      </Group>
      {open && (
        <Stack gap={4}>
          <div style={{ position: "relative" }}>
            <ViewerBoundary resetKey={url}>
              <Suspense fallback={<ViewerLoading height={460} />}>
                <RovViewer3D
                  height={460}
                  url={url}
                  posture={effectivePosture}
                  colorMode={colorMode}
                  vertical={n}
                  waterOffset={offset}
                  cg={cg}
                  cb={cb}
                  offsets={moving ? shifts : undefined}
                  move={move}
                  effect={effect}
                  moments={moments}
                  forces={forces}
                  selectedId={props.selectedId}
                  hoveredId={hovered?.id ?? null}
                  onSelect={props.onSelect}
                  onHover={(id, name) => setHovered(id !== null && name ? { id, name } : null)}
                />
              </Suspense>
            </ViewerBoundary>
            {forces && effectivePosture === "level" && cg && cb && result && (
              <Text
                size="xs"
                fw={600}
                c="grape.8"
                style={{
                  position: "absolute",
                  bottom: 8,
                  left: 10,
                  background: "rgba(255,255,255,0.85)",
                  padding: "2px 6px",
                  borderRadius: 4,
                  pointerEvents: "none",
                }}
              >
                {torqueText(cg, cb, result.buoyancy_n)}
              </Text>
            )}
            {colorMode !== "type" && <Legend mode={colorMode} max={scaleMax} />}
            {hovered && (
              <Text
                size="xs"
                fw={600}
                style={{
                  position: "absolute",
                  top: 8,
                  left: 10,
                  background: "rgba(255,255,255,0.85)",
                  padding: "2px 6px",
                  borderRadius: 4,
                  pointerEvents: "none",
                }}
              >
                {hovered.name}
              </Text>
            )}
          </div>
          {calc && (
            <MovePanel
              config={config}
              shifts={shifts}
              onShift={setShift}
              onReset={() => setShifts(new Map())}
              selectedId={props.selectedId}
              onSelect={props.onSelect}
              before={calc.before}
              after={calc.live}
              snapMm={snapMm}
              onSnap={setSnapMm}
              canEdit={canEdit}
              levelPlan={(id, axes, maxM) =>
                levelWith(base!.pieces, base!.loads, rho, g, shifts, id, axes, maxM)
              }
              levelRanking={(axes) => levelRanking(base!.pieces, base!.loads, rho, g, shifts, axes)}
            />
          )}
          <Text size="xs" c="dimmed">
            Arrastra para girar, rueda para acercar y botón derecho para desplazar. Clic en una pieza
            para seleccionarla en la tabla.{" "}
            {meshes > 0
              ? "Las piezas son la malla del CAD, colocadas en el CB de cada componente."
              : "Las formas salen de las celdas del STEP (bloques de 8 mm), colocadas en el CB de cada componente; con un .rovformas nuevo se ve la malla del CAD."}
            {showForces &&
              " Flechas: el empuje (azul) actúa en el CB y el peso (rojo) en el CG; si no están en la misma vertical forman un par que gira el ROV hasta alinearlos."}
            {colorMode === "effect" && " Azul: empuja hacia arriba; rojo: pesa (más intenso, más efecto)."}
            {(colorMode === "pitch" || colorMode === "heel") &&
              ` Mapa de calor: cuánto ${colorMode === "pitch" ? "cabecea" : "escora"} al ROV cada pieza, por su empuje y su peso respecto al CG (lo mismo que «Qué mueve el trimado»). Las piezas de un color se compensan con las del otro: lo que queda es lo que lo inclina.`}
            {effectivePosture === "floating" &&
              " Flotando: el plano azul es la superficie del agua y la parte sumergida del casco se ve teñida de azul."}
          </Text>
        </Stack>
      )}
    </Card>
  );
}
