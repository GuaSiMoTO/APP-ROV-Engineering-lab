import {
  Alert,
  Badge,
  Button,
  Card,
  FileButton,
  Grid,
  Group,
  Loader,
  Stack,
  Text,
  Tooltip,
} from "@mantine/core";
import { IconUpload, IconX } from "@tabler/icons-react";
import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query";

import type { Configuration, Silhouette, Surface, Vec3, WaterChoice } from "../api/client";
import { api } from "../api/client";
import { notifyError, notifyOk } from "../lib/notify";
import { fmt } from "../lib/units";
import { Notices, heelText, pitchText } from "./ResultsPanel";

/** Flotación en superficie de una configuración (la comparten la tarjeta y el visor 3D). */
export function useSurface(config: Configuration, water: WaterChoice | null) {
  const withVolume = config.components.filter((c) => c.installed && c.volume_m3 > 0);
  const shaped = withVolume.filter((c) => c.shape_sha256);
  const shapesKey = shaped.map((c) => `${c.id}:${c.shape_sha256}`).join(",");
  const surface = useQuery({
    queryKey: ["surface", config.id, water, config.content_hash, shapesKey],
    queryFn: () => api.surface(config.id, water!),
    enabled: water !== null && shaped.length > 0,
    placeholderData: keepPreviousData,
    retry: false,
  });
  return { surface, withVolume, shaped, shapesKey };
}

export function SurfaceCard(props: {
  config: Configuration;
  water: WaterChoice | null;
  editable: boolean;
  submergedAttitude: { bow_up_deg: number; heel_starboard_deg: number } | null;
  onChanged: () => void;
}) {
  const { config, water } = props;
  const { surface, shaped } = useSurface(config, water);

  const importShapes = useMutation({
    mutationFn: (file: File) => api.importShapes(config.id, file),
    onSuccess: (r) => {
      const parts = [`Formas de ${r.matched.length} componentes importadas.`];
      parts.push(
        r.meshes
          ? `${r.meshes} con la malla del CAD para la vista 3D.`
          : "Sin malla del CAD: la vista 3D usará las celdas (genera el fichero de nuevo con importar-step para verla).",
      );
      if (r.missing.length) parts.push(`Sin forma: ${r.missing.join(", ")}.`);
      if (r.unmatched.length) parts.push(`No corresponden a ningún componente: ${r.unmatched.join(", ")}.`);
      notifyOk(parts.join(" "));
      props.onChanged();
    },
    onError: (e) => notifyError(e, "No se han podido importar las formas"),
  });
  const removeShapes = useMutation({
    mutationFn: () => api.deleteShapes(config.id),
    onSuccess: () => {
      notifyOk("Formas quitadas.");
      props.onChanged();
    },
    onError: (e) => notifyError(e),
  });

  return (
    <Card withBorder p="sm">
      <Group justify="space-between" mb={6}>
        <Group gap="xs">
          <Text size="xs" c="dimmed" tt="uppercase" fw={600}>
            Flotando en superficie
          </Text>
          {surface.isFetching && <Loader size={12} />}
        </Group>
        {props.editable && (
          <Group gap="xs" className="no-print">
            <FileButton accept=".rovformas" onChange={(f) => f && importShapes.mutate(f)}>
              {(p) => (
                <Button
                  {...p}
                  size="xs"
                  variant="light"
                  leftSection={<IconUpload size={14} />}
                  loading={importShapes.isPending}
                >
                  {shaped.length ? "Cambiar formas" : "Importar formas (.rovformas)"}
                </Button>
              )}
            </FileButton>
            {shaped.length > 0 && (
              <Button
                size="xs"
                variant="subtle"
                color="red"
                leftSection={<IconX size={14} />}
                loading={removeShapes.isPending}
                onClick={() => removeShapes.mutate()}
              >
                Quitar formas
              </Button>
            )}
          </Group>
        )}
      </Group>

      {shaped.length === 0 ? (
        <Text size="sm" c="dimmed">
          Para calcular cómo flota en superficie (calado, trimado, escora y estabilidad) hace falta
          la forma de los componentes. <b>rovlab importar-step</b> genera, junto al CSV, un fichero{" "}
          <b>.rovformas</b>: impórtalo aquí en un borrador.
          {!props.editable && " Esta configuración no se puede editar: crea una versión."}
        </Text>
      ) : water === null ? (
        <Text size="sm" c="dimmed">
          Elige el agua para calcular.
        </Text>
      ) : (
        <>
          {surface.error && <Alert color="red">{surface.error.message}</Alert>}
          {surface.data && (
            <SurfaceSummary surface={surface.data} submergedAttitude={props.submergedAttitude} />
          )}
        </>
      )}
    </Card>
  );
}

function Row(props: { label: string; value: string; hint?: string; color?: string }) {
  return (
    <Group justify="space-between" gap="xs" wrap="nowrap">
      <Tooltip label={props.hint} disabled={!props.hint} multiline w={280}>
        <Text size="sm" c="dimmed">
          {props.label}
        </Text>
      </Tooltip>
      <Text size="sm" className="num" fw={500} c={props.color}>
        {props.value}
      </Text>
    </Group>
  );
}

/** Resultado de la flotación en superficie (también lo usa el informe). */
export function SurfaceSummary(props: {
  surface: Surface;
  submergedAttitude?: { bow_up_deg: number; heel_starboard_deg: number } | null;
}) {
  const s = props.surface;
  const shapedCount = s.components.filter((c) => c.has_shape).length;
  const out = [...s.components]
    .filter((c) => c.emerged_fraction > 0.005)
    .sort((a, b) => b.emerged_fraction * b.volume_m3 - a.emerged_fraction * a.volume_m3)
    .slice(0, 8);
  const att = s.attitude;
  const sub = props.submergedAttitude;

  return (
    <Stack gap="sm">
      {s.floats && att && s.profile && s.stern && (
        <Grid gap="xs">
          <Grid.Col span={{ base: 12, sm: 8 }}>
            <SilhouetteSvg
              silhouette={s.profile}
              title="Perfil (desde estribor)"
              labels={["popa", "proa"]}
              project={(p) => [p[0], p[2]]}
              cg={s.cg_world_m}
              cb={s.cb_world_m}
            />
          </Grid.Col>
          <Grid.Col span={{ base: 12, sm: 4 }}>
            <SilhouetteSvg
              silhouette={s.stern}
              title="Desde popa"
              labels={["babor", "estribor"]}
              project={(p) => [-p[1], p[2]]}
              cg={s.cg_world_m}
              cb={s.cb_world_m}
            />
          </Grid.Col>
        </Grid>
      )}

      <Grid gap="md">
        <Grid.Col span={{ base: 12, sm: 6 }}>
          <Stack gap={2}>
            {s.floats && att ? (
              <>
                <Group gap="xs">
                  <Text fw={600}>{pitchText(att.bow_up_deg)}</Text>
                </Group>
                <Text fw={600}>{heelText(att.heel_starboard_deg)}</Text>
                {sub && (
                  <Text size="xs" c="dimmed">
                    Totalmente sumergido: {pitchText(sub.bow_up_deg).toLowerCase()},{" "}
                    {heelText(sub.heel_starboard_deg).toLowerCase()}.
                  </Text>
                )}
                <Group gap="xs" mt={4}>
                  <Badge color={s.stable ? "teal" : "red"} variant="light">
                    {s.stable ? "estable" : "inestable"}
                  </Badge>
                  <Text size="xs" c="dimmed">
                    {fmt(s.emerged_volume_fraction * 100, 1)} % del volumen fuera del agua
                  </Text>
                </Group>
              </>
            ) : (
              <Text fw={600} c="red.8">
                No flota: se hunde.
              </Text>
            )}
          </Stack>
        </Grid.Col>
        <Grid.Col span={{ base: 12, sm: 6 }}>
          <Stack gap={2}>
            <Row
              label="Reserva de flotabilidad"
              value={`${fmt(s.reserve_buoyancy_kg, 3, { sign: true })} kg`}
              hint="Flotabilidad neta totalmente sumergido: el peso que podría añadirse antes de que se hunda."
            />
            {s.floats && (
              <>
                <Row
                  label="Sobresale"
                  value={`${fmt(s.freeboard_m * 1000, 0)} mm`}
                  hint="Altura del punto más alto sobre el agua."
                />
                <Row
                  label="Calado"
                  value={`${fmt(s.draft_m * 1000, 0)} mm`}
                  hint="Profundidad del punto más bajo."
                />
                {s.gm_transverse_m !== null && (
                  <Row
                    label="GM transversal"
                    value={`${fmt(s.gm_transverse_m * 1000, 1)} mm`}
                    hint="Altura metacéntrica en escora: cuanto mayor, más se resiste a escorar. Negativa = vuelca."
                    color={s.gm_transverse_m <= 0 ? "red.8" : undefined}
                  />
                )}
                {s.gm_longitudinal_m !== null && (
                  <Row
                    label="GM longitudinal"
                    value={`${fmt(s.gm_longitudinal_m * 1000, 1)} mm`}
                    hint="Altura metacéntrica en cabeceo."
                    color={s.gm_longitudinal_m <= 0 ? "red.8" : undefined}
                  />
                )}
                <Row
                  label="Área de flotación"
                  value={`${fmt(s.waterplane_area_m2 * 1e4, 0)} cm²`}
                  hint="Superficie que corta el plano del agua."
                />
              </>
            )}
          </Stack>
        </Grid.Col>
      </Grid>

      {out.length > 0 && (
        <div>
          <Text size="xs" c="dimmed" fw={600} mb={2}>
            Fuera del agua (parte de su volumen)
          </Text>
          <Group gap={6}>
            {out.map((c) => (
              <Badge key={`${c.component_id}-${c.name}`} variant="outline" color="gray" tt="none">
                {c.name} · {fmt(c.emerged_fraction * 100, 0)} %
              </Badge>
            ))}
          </Group>
        </div>
      )}

      {s.notices.length > 0 && <Notices notices={s.notices} />}

      <Text size="xs" c="dimmed">
        Formas de {shapedCount} de {s.components.length} componentes (
        {fmt(s.shaped_volume_fraction * 100, 0)} % del volumen) · {s.environment.name} (ρ ={" "}
        {fmt(s.environment.water_density_kg_m3, 1)} kg/m³) · motor {s.engine_version}
      </Text>
    </Stack>
  );
}

function SilhouetteSvg(props: {
  silhouette: Silhouette;
  title: string;
  labels: [string, string];
  project: (p: Vec3) => [number, number];
  cg: Vec3 | null | undefined;
  cb: Vec3 | null | undefined;
}) {
  const { silhouette: s } = props;
  const mm = 1000;
  const cell = s.cell_m * mm;
  let width = 0;
  let path = "";
  s.rows.forEach((row, k) => {
    const y = -(s.v0_m * mm + (k + 1) * cell);
    for (let i = 0; i + 1 < row.length; i += 2) {
      const x = s.u0_m * mm + row[i]! * cell;
      const w = row[i + 1]! * cell;
      width = Math.max(width, row[i]! + row[i + 1]!);
      path += `M${x.toFixed(1)} ${y.toFixed(1)}h${w.toFixed(1)}v${cell.toFixed(1)}h${(-w).toFixed(1)}z`;
    }
  });
  const umin = s.u0_m * mm;
  const umax = umin + width * cell;
  const vmin = s.v0_m * mm;
  const vmax = vmin + s.rows.length * cell;
  const top = Math.max(vmax, 0);
  const bottom = Math.min(vmin, 0);
  const pad = Math.max(umax - umin, top - bottom) * 0.08;
  const vb = [umin - pad, -(top + pad), umax - umin + 2 * pad, top - bottom + 2 * pad];
  const marker = (p: Vec3 | null | undefined) => (p ? props.project(p).map((v) => v * mm) : null);
  const g = marker(props.cg);
  const b = marker(props.cb);
  // Tamaños proporcionales a la media de ancho y alto: parecidos en las dos vistas.
  const size = Math.sqrt(vb[2]! * vb[3]!);
  const r = size * 0.02;
  const font = size * 0.04;

  return (
    <div>
      <Text size="xs" fw={600} ta="center">
        {props.title}
      </Text>
      <svg
        viewBox={vb.map((v) => v.toFixed(1)).join(" ")}
        width="100%"
        style={{
          maxHeight: 240,
          background: "white",
          border: "1px solid var(--mantine-color-gray-3)",
          borderRadius: 4,
        }}
      >
        <path d={path} fill="var(--mantine-color-dark-3)" />
        <rect
          x={vb[0]}
          y={0}
          width={vb[2]}
          height={-bottom + pad}
          fill="var(--mantine-color-cyan-4)"
          fillOpacity={0.3}
        />
        <line
          x1={vb[0]}
          x2={vb[0]! + vb[2]!}
          y1={0}
          y2={0}
          stroke="var(--mantine-color-cyan-8)"
          strokeWidth={r / 3}
        />
        {b && <circle cx={b[0]} cy={-b[1]!} r={r} fill="var(--mantine-color-blue-6)" />}
        {g && (
          <g>
            <circle cx={g[0]} cy={-g[1]!} r={r} fill="white" stroke="black" strokeWidth={r / 4} />
            <line x1={g[0]! - r} x2={g[0]! + r} y1={-g[1]!} y2={-g[1]!} stroke="black" strokeWidth={r / 4} />
            <line x1={g[0]} x2={g[0]} y1={-g[1]! - r} y2={-g[1]! + r} stroke="black" strokeWidth={r / 4} />
          </g>
        )}
        <text x={vb[0]! + font * 0.3} y={-font * 0.4} fontSize={font} fill="#999">
          ← {props.labels[0]}
        </text>
        <text x={vb[0]! + vb[2]! - font * 0.3} y={-font * 0.4} fontSize={font} fill="#999" textAnchor="end">
          {props.labels[1]} →
        </text>
      </svg>
    </div>
  );
}
