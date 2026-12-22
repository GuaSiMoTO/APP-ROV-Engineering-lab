import { Alert, Button, Card, Group, Loader, SegmentedControl, Stack, Text, Tooltip } from "@mantine/core";
import { useLocalStorage } from "@mantine/hooks";
import { IconCube, IconDownload } from "@tabler/icons-react";
import { Component as ReactComponent, lazy, Suspense, useMemo, useState, type ReactNode } from "react";

import type { Configuration, Result, WaterChoice } from "../api/client";
import type { ColorMode, Posture } from "./RovViewer3D";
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

  return (
    <Card withBorder p="sm">
      <Group justify="space-between" mb={open ? "xs" : 0}>
        <Group gap="xs">
          <Text size="xs" c="dimmed" tt="uppercase" fw={600}>
            Vista 3D
          </Text>
          {open && (
            <Text size="xs" c="dimmed">
              {shaped.length} de {withVolume.length} componentes con forma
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
                  selectedId={props.selectedId}
                  hoveredId={hovered?.id ?? null}
                  onSelect={props.onSelect}
                  onHover={(id, name) => setHovered(id !== null && name ? { id, name } : null)}
                />
              </Suspense>
            </ViewerBoundary>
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
            para seleccionarla en la tabla. Las formas salen de las celdas del STEP (bloques de 8
            mm), colocadas en el CB de cada componente.
            {colorMode === "effect" && " Azul: empuja hacia arriba; rojo: pesa (más intenso, más efecto)."}
            {effectivePosture === "floating" && " Flotando: el plano azul es la superficie del agua."}
          </Text>
        </Stack>
      )}
    </Card>
  );
}
