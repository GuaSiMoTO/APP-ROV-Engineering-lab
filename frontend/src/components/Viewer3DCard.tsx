import { Alert, Button, Card, Checkbox, Group, Loader, SegmentedControl, Stack, Text, Tooltip } from "@mantine/core";
import { useLocalStorage } from "@mantine/hooks";
import { IconCube, IconDownload } from "@tabler/icons-react";
import { Component as ReactComponent, lazy, Suspense, useMemo, useState, type ReactNode } from "react";

import type { Configuration, Result, WaterChoice } from "../api/client";
import type { ColorMode, Posture } from "./RovViewer3D";
import { fmt } from "../lib/units";
import { useSurface } from "./SurfaceCard";

// three.js solo se descarga al abrir el visor.
const RovViewer3D = lazy(() => import("./RovViewer3D"));

class ViewerBoundary extends ReactComponent<{ children: ReactNode; resetKey: string }, { error: string | null }> {
  state = { error: null as string | null };
  static getDerivedStateFromError(e: unknown) {
    return { error: e instanceof Error ? e.message : String(e) };
  }
  componentDidUpdate(prev: { resetKey: string }) {
    if (prev.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null });
  }
  render() {
    if (this.state.error) {
      return <Alert color="red">No se ha podido mostrar el modelo 3D: {this.state.error}</Alert>;
    }
    return this.props.children;
  }
}

/** Huella corta para que el navegador pida el modelo de nuevo cuando cambia. */
function shortHash(text: string): string {
  let h = 5381;
  for (let i = 0; i < text.length; i++) h = ((h << 5) + h + text.charCodeAt(i)) | 0;
  return (h >>> 0).toString(36);
}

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

function vertical(bowUpDeg: number, heelStbDeg: number): [number, number, number] {
  const t = (bowUpDeg * Math.PI) / 180;
  const f = (heelStbDeg * Math.PI) / 180;
  return [Math.sin(t), Math.cos(t) * Math.sin(f), Math.cos(t) * Math.cos(f)];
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
  const [open, setOpen] = useLocalStorage<boolean>({ key: "rovlab.show3d", defaultValue: false });
  const [posture, setPosture] = useState<Posture>("level");
  const [colorMode, setColorMode] = useState<ColorMode>("type");
  const [showForces, setShowForces] = useLocalStorage<boolean>({ key: "rovlab.show3dForces", defaultValue: true });
  const [hovered, setHovered] = useState<{ id: number; name: string } | null>(null);
  const { surface, shaped, withVolume, shapesKey } = useSurface(config, open ? props.water : null);

  const version = shortHash(`${config.content_hash ?? ""}|${shapesKey}`);
  const url = `/api/v1/configurations/${config.id}/model.glb?v=${version}`;
  const effect = useMemo(
    () =>
      new Map(
        (result?.contributions ?? [])
          .filter((c) => c.component_id !== null && c.component_id !== undefined)
          .map((c) => [c.component_id!, c.net_buoyancy_kg]),
      ),
    [result],
  );

  const att = result?.attitude ?? null;
  const floating = surface.data?.floats ? surface.data : null;
  let n: [number, number, number] | null = null;
  let offset: number | null = null;
  if (posture === "rest" && att) n = vertical(att.bow_up_deg, att.heel_starboard_deg);
  if (posture === "floating" && floating) {
    n = floating.waterplane_normal as [number, number, number];
    offset = floating.waterplane_offset_m;
  }
  const effectivePosture: Posture = n ? posture : "level";
  const meshes = config.components.filter((c) => c.installed && c.volume_m3 > 0 && c.mesh_sha256).length;

  // Flotando, el CB de la parte sumergida está en la vertical del CG (equilibrio): a la
  // diferencia de profundidades entre ambos, a lo largo de la vertical.
  let floatingCb: [number, number, number] | null = null;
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
                  { value: "floating", label: "Flotando", disabled: !floating },
                ]}
              />
              <SegmentedControl
                size="xs"
                value={colorMode}
                onChange={(v) => setColorMode(v as ColorMode)}
                data={[
                  { value: "type", label: "Tipo" },
                  { value: "effect", label: "Flota / pesa" },
                ]}
              />
              <Checkbox
                size="xs"
                label="Fuerzas"
                checked={showForces}
                onChange={(e) => setShowForces(e.currentTarget.checked)}
              />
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
              <Suspense
                fallback={
                  <Group h={460} justify="center">
                    <Loader size="sm" />
                    <Text size="sm" c="dimmed">
                      Cargando el modelo…
                    </Text>
                  </Group>
                }
              >
                <RovViewer3D
                  height={460}
                  url={url}
                  posture={effectivePosture}
                  colorMode={colorMode}
                  vertical={n}
                  waterOffset={offset}
                  cg={(result?.cg_m as [number, number, number] | undefined) ?? null}
                  cb={(result?.cb_m as [number, number, number] | undefined) ?? null}
                  effect={effect}
                  forces={forces}
                  selectedId={props.selectedId}
                  hoveredId={hovered?.id ?? null}
                  onSelect={props.onSelect}
                  onHover={(id, name) => setHovered(id !== null && name ? { id, name } : null)}
                />
              </Suspense>
            </ViewerBoundary>
            {forces && effectivePosture === "level" && result?.cg_m && result.cb_m && (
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
                {torqueText(result.cg_m, result.cb_m, result.buoyancy_n)}
              </Text>
            )}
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
          <Text size="xs" c="dimmed">
            Arrastra para girar, rueda para acercar y botón derecho para desplazar. Clic en una pieza
            para seleccionarla en la tabla.{" "}
            {meshes > 0
              ? "Las piezas son la malla del CAD, colocadas en el CB de cada componente."
              : "Las formas salen de las celdas del STEP (bloques de 8 mm), colocadas en el CB de cada componente; con un .rovformas nuevo se ve la malla del CAD."}
            {showForces &&
              " Flechas: el empuje (azul) actúa en el CB y el peso (rojo) en el CG; si no están en la misma vertical forman un par que gira el ROV hasta alinearlos."}
            {colorMode === "effect" && " Azul: empuja hacia arriba; rojo: pesa (más intenso, más efecto)."}
            {effectivePosture === "floating" && " Flotando: el plano azul es la superficie del agua."}
          </Text>
        </Stack>
      )}
    </Card>
  );
}
