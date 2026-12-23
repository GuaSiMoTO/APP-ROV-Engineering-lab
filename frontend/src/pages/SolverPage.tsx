// Solver de lastre, espuma y recolocaciones: el técnico define dónde se puede añadir lastre o
// espuma y qué piezas se pueden mover; el solver propone alternativas y cada una se puede
// convertir en un escenario (configuración derivada en borrador).
import {
  ActionIcon,
  Alert,
  Anchor,
  Badge,
  Breadcrumbs,
  Button,
  Card,
  Grid,
  Group,
  List,
  Loader,
  Modal,
  NumberInput,
  Select,
  SimpleGrid,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
  Tooltip,
} from "@mantine/core";
import { IconCube, IconDeviceFloppy, IconPlus, IconSearch, IconTrash } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router";

import {
  api,
  type Alternative,
  type Configuration,
  type Minimize,
  type MountPoint,
  type Movable,
  type ResultSummary,
  type SolveResult,
  type SolverSettings,
  type Vec3,
} from "../api/client";
import { ProposalViewerModal } from "../components/ProposalViewer";
import { heelText, pitchText } from "../components/ResultsPanel";
import { Num } from "../components/Num";
import { WaterBar } from "../components/WaterBar";
import { useAuth } from "../lib/auth";
import { notifyError, notifyOk } from "../lib/notify";
import { fmt } from "../lib/units";
import { useDepth, useWater } from "../lib/water";

const LEAD = 11340;
const FOAM = 288;

const MINIMIZE: { value: Minimize; label: string }[] = [
  { value: "combined", label: "Equilibrio entre masa y cambios" },
  { value: "mass", label: "La menor masa añadida" },
  { value: "changes", label: "El menor número de cambios" },
];

const AXES = ["X", "Y", "Z"] as const;

/** Ajustes con todos los campos presentes (la API rellena los que faltan con sus valores por defecto). */
type Settings = Required<SolverSettings>;

const DEFAULT_OBJECTIVE: Settings["objective"] = {
  net_buoyancy_min_kg: 0.05,
  net_buoyancy_max_kg: 0.3,
  pitch_tolerance_deg: 1,
  roll_tolerance_deg: 1,
  bg_min_m: 0,
  minimize: "combined",
};

function complete(s: SolverSettings): Settings {
  return {
    points: s.points ?? [],
    movables: s.movables ?? [],
    objective: s.objective ?? DEFAULT_OBJECTIVE,
    alternatives: s.alternatives,
    max_levers: s.max_levers,
  };
}

function newPoint(n: number): MountPoint {
  return {
    name: `Punto ${n}`,
    kind: "ballast",
    position_m: [0, 0, -0.1],
    max_amount: 1,
    step: 0.05,
    density_kg_m3: null,
  };
}

function setVec(v: Vec3 | number[], axis: number, value: number): Vec3 {
  const out: Vec3 = [v[0] ?? 0, v[1] ?? 0, v[2] ?? 0];
  out[axis] = value;
  return out;
}

export function SolverPage() {
  const configId = Number(useParams().configId);
  const { canEdit } = useAuth();
  const queryClient = useQueryClient();
  const [water, setWater] = useWater();
  const [depth, setDepth] = useDepth();
  const config = useQuery({
    queryKey: ["configuration", configId],
    queryFn: () => api.configuration(configId),
  });
  const rovId = config.data?.rov_id;
  const environments = useQuery({ queryKey: ["environments"], queryFn: api.environments });
  const stored = useQuery({
    queryKey: ["solver-settings", rovId],
    queryFn: () => api.solverSettings(rovId!),
    enabled: rovId !== undefined,
  });
  const [settings, setSettings] = useState<Settings | null>(null);
  const [searchedWith, setSearchedWith] = useState<string | null>(null);
  useEffect(() => {
    if (stored.data && settings === null) setSettings(complete(stored.data));
  }, [stored.data, settings]);

  const solve = useMutation({
    mutationFn: (s: SolverSettings) => api.solve(configId, s, water!, depth),
    onSuccess: (_, s) => setSearchedWith(JSON.stringify([s, water, depth])),
    onError: (e) => notifyError(e),
  });
  const save = useMutation({
    mutationFn: (s: SolverSettings) => api.saveSolverSettings(rovId!, s),
    onSuccess: (s) => {
      queryClient.setQueryData(["solver-settings", rovId], complete(s));
      notifyOk("Ajustes del solver guardados para este ROV.");
    },
    onError: (e) => notifyError(e),
  });

  if (config.isLoading || stored.isLoading || settings === null) {
    if (config.error) return <Alert color="red">{config.error.message}</Alert>;
    if (stored.error) return <Alert color="red">{stored.error.message}</Alert>;
    return <Loader />;
  }
  const data = config.data!;
  const unsaved = !stored.data || JSON.stringify(settings) !== JSON.stringify(complete(stored.data));
  const stale =
    solve.data !== undefined && searchedWith !== JSON.stringify([settings, water, depth]);
  const update = (patch: Partial<Settings>) => setSettings({ ...settings, ...patch });
  const nothing = settings.points.length === 0 && settings.movables.length === 0;

  return (
    <Stack gap="sm" maw={1400} mx="auto">
      <Breadcrumbs>
        <Anchor component={Link} to="/">
          ROV
        </Anchor>
        <Anchor component={Link} to={`/rovs/${data.rov_id}`}>
          {data.rov_code}
        </Anchor>
        <Anchor component={Link} to={`/configurations/${data.id}`}>
          {data.name}
        </Anchor>
        <Text>Solver</Text>
      </Breadcrumbs>
      <Group justify="space-between" align="flex-end">
        <div>
          <Title order={3}>Solver de lastre y espuma</Title>
          <Text size="sm" c="dimmed">
            Propone dónde añadir lastre o espuma y qué mover para llegar al objetivo. No cambia
            «{data.name}»: cada propuesta se puede convertir en un escenario nuevo.
          </Text>
        </div>
        <Group gap="xs">
          <Tooltip
            label={canEdit ? "Los puntos y movibles son del ROV: valen para todas sus configuraciones" : "Solo consulta: puedes probar, pero no guardar"}
            multiline
            w={260}
          >
            <Button
              size="xs"
              variant="default"
              leftSection={<IconDeviceFloppy size={14} />}
              disabled={!canEdit || !unsaved}
              loading={save.isPending}
              onClick={() => save.mutate(settings)}
            >
              Guardar ajustes
            </Button>
          </Tooltip>
          <Button
            size="xs"
            leftSection={<IconSearch size={14} />}
            disabled={water === null || nothing}
            loading={solve.isPending}
            onClick={() => solve.mutate(settings)}
          >
            Buscar alternativas
          </Button>
        </Group>
      </Group>
      <WaterBar
        environments={environments.data ?? []}
        water={water}
        onWater={setWater}
        depth={depth}
        onDepth={setDepth}
      />

      <Grid gap="sm">
        <Grid.Col span={{ base: 12, lg: 7 }}>
          <Stack gap="sm">
            <ObjectiveCard settings={settings} onChange={update} />
            <PointsCard points={settings.points} onChange={(points) => update({ points })} />
            <MovablesCard
              config={data}
              movables={settings.movables}
              onChange={(movables) => update({ movables })}
            />
          </Stack>
        </Grid.Col>
        <Grid.Col span={{ base: 12, lg: 5 }}>
          <Stack gap="sm">
            {water === null && <Alert color="orange">Elige el agua para calcular.</Alert>}
            {nothing && (
              <Alert color="blue">
                Añade al menos un punto de montaje o una pieza que se pueda mover.
              </Alert>
            )}
            {stale && (
              <Alert color="yellow" p="xs">
                Has cambiado los ajustes: vuelve a buscar para actualizar las propuestas.
              </Alert>
            )}
            {solve.data && (
              <SolveResults config={data} result={solve.data} canEdit={canEdit} />
            )}
          </Stack>
        </Grid.Col>
      </Grid>
    </Stack>
  );
}

function ObjectiveCard(props: {
  settings: Settings;
  onChange: (patch: Partial<Settings>) => void;
}) {
  const o = props.settings.objective;
  const set = (patch: Partial<typeof o>) => props.onChange({ objective: { ...o, ...patch } });
  return (
    <Card withBorder p="sm">
      <Title order={5} mb="xs">
        Objetivo
      </Title>
      <SimpleGrid cols={{ base: 2, sm: 4 }} spacing="xs">
        <Num
          label="Flotabilidad mín. [kg]"
          w={150}
          factor={1}
          value={o.net_buoyancy_min_kg}
          onChange={(v) => set({ net_buoyancy_min_kg: v ?? 0 })}
        />
        <Num
          label="Flotabilidad máx. [kg]"
          w={150}
          factor={1}
          value={o.net_buoyancy_max_kg}
          onChange={(v) => set({ net_buoyancy_max_kg: v ?? 0 })}
        />
        <Num
          label="Cabeceo ± [°]"
          w={150}
          factor={1}
          min={0}
          value={o.pitch_tolerance_deg}
          onChange={(v) => set({ pitch_tolerance_deg: v ?? 1 })}
        />
        <Num
          label="Escora ± [°]"
          w={150}
          factor={1}
          min={0}
          value={o.roll_tolerance_deg}
          onChange={(v) => set({ roll_tolerance_deg: v ?? 1 })}
        />
        <Num
          label="BG mínimo [mm]"
          w={150}
          factor={1000}
          min={0}
          decimals={1}
          value={o.bg_min_m}
          onChange={(v) => set({ bg_min_m: v ?? 0 })}
        />
        <Select
          size="xs"
          label="Preferir"
          data={MINIMIZE}
          value={o.minimize}
          onChange={(v) => v && set({ minimize: v as Minimize })}
          allowDeselect={false}
        />
        <NumberInput
          size="xs"
          label="Propuestas"
          w={150}
          min={1}
          max={20}
          value={props.settings.alternatives}
          onChange={(v) => typeof v === "number" && props.onChange({ alternatives: v })}
        />
        <Tooltip label="Cuántos puntos o piezas puede tocar cada propuesta" withArrow>
          <NumberInput
            size="xs"
            label="Cambios máx."
            w={150}
            min={1}
            max={4}
            value={props.settings.max_levers}
            onChange={(v) => typeof v === "number" && props.onChange({ max_levers: v })}
          />
        </Tooltip>
      </SimpleGrid>
      <Text size="xs" c="dimmed" mt={6}>
        Flotabilidad positiva = flota. Un ROV suele dejarse ligeramente positivo para que suba
        solo si pierde la propulsión.
      </Text>
    </Card>
  );
}

function PointsCard(props: { points: MountPoint[]; onChange: (p: MountPoint[]) => void }) {
  const { points } = props;
  const set = (i: number, patch: Partial<MountPoint>) =>
    props.onChange(points.map((p, k) => (k === i ? { ...p, ...patch } : p)));
  return (
    <Card withBorder p="sm">
      <Group justify="space-between" mb="xs">
        <div>
          <Title order={5}>Puntos de montaje</Title>
          <Text size="xs" c="dimmed">
            Sitios donde se puede atornillar lastre o espuma. Posición del centro de la pieza en mm.
          </Text>
        </div>
        <Button
          size="xs"
          variant="light"
          leftSection={<IconPlus size={14} />}
          onClick={() => props.onChange([...points, newPoint(points.length + 1)])}
        >
          Añadir punto
        </Button>
      </Group>
      {points.length > 0 && (
        <Table verticalSpacing={4} horizontalSpacing={4}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Nombre</Table.Th>
              <Table.Th>Tipo</Table.Th>
              <Table.Th>X · Y · Z [mm]</Table.Th>
              <Table.Th>Máximo</Table.Th>
              <Table.Th>Incremento</Table.Th>
              <Table.Th>Densidad [kg/m³]</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {points.map((p, i) => {
              const foam = p.kind === "foam";
              const factor = foam ? 1000 : 1; // L o kg
              const unit = foam ? "L" : "kg";
              return (
                <Table.Tr key={i}>
                  <Table.Td>
                    <TextInput
                      size="xs"
                      w={130}
                      value={p.name}
                      onChange={(e) => set(i, { name: e.currentTarget.value })}
                    />
                  </Table.Td>
                  <Table.Td>
                    <Select
                      size="xs"
                      w={95}
                      allowDeselect={false}
                      data={[
                        { value: "ballast", label: "Lastre" },
                        { value: "foam", label: "Espuma" },
                      ]}
                      value={p.kind}
                      onChange={(v) =>
                        v &&
                        v !== p.kind &&
                        set(
                          i,
                          v === "foam"
                            ? { kind: "foam", max_amount: 0.002, step: 0.00025, density_kg_m3: null }
                            : { kind: "ballast", max_amount: 1, step: 0.05, density_kg_m3: null },
                        )
                      }
                    />
                  </Table.Td>
                  <Table.Td>
                    <Group gap={2} wrap="nowrap">
                      {AXES.map((_, a) => (
                        <Num
                          key={a}
                          w={62}
                          factor={1000}
                          decimals={0}
                          value={p.position_m[a]}
                          onChange={(v) => set(i, { position_m: setVec(p.position_m, a, v ?? 0) })}
                        />
                      ))}
                    </Group>
                  </Table.Td>
                  <Table.Td>
                    <Group gap={4} wrap="nowrap">
                      <Num
                        w={64}
                        factor={factor}
                        value={p.max_amount}
                        min={0}
                        onChange={(v) => set(i, { max_amount: v ?? 0 })}
                      />
                      <Text size="xs">{unit}</Text>
                    </Group>
                  </Table.Td>
                  <Table.Td>
                    <Group gap={4} wrap="nowrap">
                      <Num
                        w={64}
                        factor={factor}
                        value={p.step}
                        min={0}
                        onChange={(v) => set(i, { step: v ?? 0 })}
                      />
                      <Text size="xs">{unit}</Text>
                    </Group>
                  </Table.Td>
                  <Table.Td>
                    <Num
                      w={80}
                      factor={1}
                      decimals={0}
                      min={1}
                      value={p.density_kg_m3}
                      placeholder={String(foam ? FOAM : LEAD)}
                      onChange={(v) => set(i, { density_kg_m3: v })}
                    />
                  </Table.Td>
                  <Table.Td>
                    <ActionIcon
                      variant="subtle"
                      color="red"
                      aria-label="Quitar punto"
                      onClick={() => props.onChange(points.filter((_, k) => k !== i))}
                    >
                      <IconTrash size={14} />
                    </ActionIcon>
                  </Table.Td>
                </Table.Tr>
              );
            })}
          </Table.Tbody>
        </Table>
      )}
      <Text size="xs" c="dimmed" mt={4}>
        Densidad vacía: plomo {LEAD.toLocaleString("es-ES")} kg/m³, espuma {FOAM} kg/m³ (R-3318).
        El lastre se da en kg y la espuma en litros.
      </Text>
    </Card>
  );
}

function MovablesCard(props: {
  config: Configuration;
  movables: Movable[];
  onChange: (m: Movable[]) => void;
}) {
  const names = useMemo(
    () => [...new Set(props.config.components.filter((c) => c.installed).map((c) => c.name))],
    [props.config.components],
  );
  const { movables } = props;
  const set = (i: number, patch: Partial<Movable>) =>
    props.onChange(movables.map((m, k) => (k === i ? { ...m, ...patch } : m)));
  const free = names.filter((n) => !movables.some((m) => m.component_name === n));
  return (
    <Card withBorder p="sm">
      <Group justify="space-between" mb="xs">
        <div>
          <Title order={5}>Piezas que se pueden mover</Title>
          <Text size="xs" c="dimmed">
            Rango de desplazamiento desde su posición actual, en mm (− hacia popa, babor→estribor
            o abajo). Un eje con mínimo y máximo 0 no se mueve.
          </Text>
        </div>
        <Button
          size="xs"
          variant="light"
          leftSection={<IconPlus size={14} />}
          disabled={free.length === 0}
          onClick={() =>
            props.onChange([
              ...movables,
              {
                component_name: free[0]!,
                min_shift_m: [-0.05, 0, 0],
                max_shift_m: [0.05, 0, 0],
                step_m: 0.01,
              },
            ])
          }
        >
          Añadir pieza
        </Button>
      </Group>
      {movables.length > 0 && (
        <Table verticalSpacing={4} horizontalSpacing={4}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Componente</Table.Th>
              {AXES.map((a) => (
                <Table.Th key={a}>{a} mín · máx</Table.Th>
              ))}
              <Table.Th>Paso [mm]</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {movables.map((m, i) => {
              const missing = !names.includes(m.component_name);
              return (
                <Table.Tr key={i}>
                  <Table.Td>
                    <Select
                      size="xs"
                      w={170}
                      searchable
                      allowDeselect={false}
                      error={missing ? "No está en esta configuración" : undefined}
                      data={[
                        ...new Set([
                          m.component_name,
                          ...names.filter(
                            (n) => !movables.some((x, k) => k !== i && x.component_name === n),
                          ),
                        ]),
                      ]}
                      value={m.component_name}
                      onChange={(v) => v && set(i, { component_name: v })}
                    />
                  </Table.Td>
                  {AXES.map((_, a) => (
                    <Table.Td key={a}>
                      <Group gap={2} wrap="nowrap">
                        <Num
                          w={56}
                          factor={1000}
                          decimals={0}
                          value={m.min_shift_m[a]}
                          onChange={(v) =>
                            set(i, { min_shift_m: setVec(m.min_shift_m, a, Math.min(0, v ?? 0)) })
                          }
                        />
                        <Num
                          w={56}
                          factor={1000}
                          decimals={0}
                          value={m.max_shift_m[a]}
                          onChange={(v) =>
                            set(i, { max_shift_m: setVec(m.max_shift_m, a, Math.max(0, v ?? 0)) })
                          }
                        />
                      </Group>
                    </Table.Td>
                  ))}
                  <Table.Td>
                    <Num
                      w={56}
                      factor={1000}
                      decimals={0}
                      min={1}
                      value={m.step_m}
                      onChange={(v) => set(i, { step_m: v ?? 0.01 })}
                    />
                  </Table.Td>
                  <Table.Td>
                    <ActionIcon
                      variant="subtle"
                      color="red"
                      aria-label="Quitar pieza"
                      onClick={() => props.onChange(movables.filter((_, k) => k !== i))}
                    >
                      <IconTrash size={14} />
                    </ActionIcon>
                  </Table.Td>
                </Table.Tr>
              );
            })}
          </Table.Tbody>
        </Table>
      )}
    </Card>
  );
}

// --- resultados ---------------------------------------------------------------------------

function changeLines(alt: Alternative): string[] {
  const lines = alt.additions.map((a) => {
    if (a.point.kind === "foam") {
      const n = Math.round(a.amount / a.point.step);
      return `Espuma en «${a.point.name}»: ${fmt(a.amount * 1000, 2)} L (${n} × ${fmt(a.point.step * 1000, 2)} L)`;
    }
    const n = Math.round(a.amount / a.point.step);
    return `Lastre en «${a.point.name}»: ${fmt(a.amount, 3)} kg (${n} × ${fmt(a.point.step * 1000, 0)} g)`;
  });
  for (const m of alt.moves) {
    const parts = m.shift_m
      .map((s, a) => (Math.abs(s) > 1e-9 ? `${fmt(s * 1000, 0, { sign: true })} mm en ${AXES[a]}` : null))
      .filter(Boolean);
    lines.push(`Mover «${m.component_name}» ${parts.join(", ")}`);
  }
  return lines;
}

function Figures({ r }: { r: ResultSummary }) {
  const att = r.attitude;
  return (
    <Stack gap={0}>
      <Text size="sm" className="num">
        Flotabilidad <b>{fmt(r.net_buoyancy_kg, 3, { sign: true })} kg</b>
      </Text>
      {att ? (
        <Text size="sm">
          {pitchText(att.bow_up_deg)} · {heelText(att.heel_starboard_deg)}
        </Text>
      ) : (
        <Text size="sm" c="red">
          Sin equilibrio estable
        </Text>
      )}
      {r.effective_offset_m && (
        <Text size="xs" c="dimmed" className="num">
          BG vertical {fmt(r.effective_offset_m[2] * 1000, 1)} mm · masa {fmt(r.total_mass_kg, 3)} kg
        </Text>
      )}
    </Stack>
  );
}

function SolveResults(props: {
  config: Configuration;
  result: SolveResult;
  canEdit: boolean;
}) {
  const { result } = props;
  const [creating, setCreating] = useState<number | null>(null);
  const [viewing, setViewing] = useState<number | null>(null);
  const [created, setCreated] = useState<Record<number, Configuration>>({});
  const meeting = result.alternatives.filter((a) => a.meets).length;
  return (
    <Stack gap="sm">
      <Card withBorder p="sm">
        <Group justify="space-between">
          <Text size="xs" c="dimmed" tt="uppercase" fw={600}>
            Ahora
          </Text>
          <Badge color={result.base_meets ? "green" : "gray"} variant="light">
            {result.base_meets ? "ya cumple" : "no cumple"}
          </Badge>
        </Group>
        <Figures r={result.base} />
        {result.base_violations.length > 0 && (
          <Text size="xs" c="dimmed">
            {result.base_violations.join(" · ")}
          </Text>
        )}
      </Card>
      <Text size="xs" c="dimmed">
        {meeting > 0
          ? `${meeting} propuesta${meeting > 1 ? "s" : ""} cumple${meeting > 1 ? "n" : ""} el objetivo.`
          : "Ninguna combinación cumple el objetivo: se muestran las más cercanas."}{" "}
        {result.method === "exhaustive"
          ? `Probadas todas las combinaciones (${result.evaluated.toLocaleString("es-ES")}).`
          : `Búsqueda por optimización (${result.evaluated.toLocaleString("es-ES")} combinaciones evaluadas).`}{" "}
        {result.environment.name}.
      </Text>
      {result.alternatives.map((alt, i) => (
        <Card key={i} withBorder p="sm" style={alt.meets ? undefined : { opacity: 0.85 }}>
          <Group justify="space-between" mb={4}>
            <Group gap="xs">
              <Title order={5}>Propuesta {i + 1}</Title>
              <Badge color={alt.meets ? "green" : "orange"} variant="light">
                {alt.meets ? "cumple" : "no cumple"}
              </Badge>
            </Group>
            <Text size="xs" c="dimmed" className="num">
              +{fmt(alt.added_mass_kg, 3)} kg · {alt.changes} cambio{alt.changes === 1 ? "" : "s"}
            </Text>
          </Group>
          <List size="sm" spacing={0} mb={6}>
            {changeLines(alt).map((line) => (
              <List.Item key={line}>{line}</List.Item>
            ))}
          </List>
          <Figures r={alt.result} />
          {alt.violations.length > 0 && (
            <Text size="xs" c="orange.8">
              {alt.violations.join(" · ")}
            </Text>
          )}
          <Group justify="flex-end" mt={6} gap="xs">
            <Button size="xs" variant="default" leftSection={<IconCube size={14} />} onClick={() => setViewing(i)}>
              Ver en 3D
            </Button>
            {created[i] ? (
              <>
                <Anchor component={Link} size="sm" to={`/configurations/${created[i].id}`}>
                  Abrir «{created[i].name}»
                </Anchor>
                <Anchor
                  component={Link}
                  size="sm"
                  to={`/comparar?ids=${props.config.id},${created[i].id}`}
                >
                  Comparar
                </Anchor>
              </>
            ) : (
              props.canEdit && (
                <Button size="xs" variant="light" onClick={() => setCreating(i)}>
                  Crear escenario
                </Button>
              )
            )}
          </Group>
        </Card>
      ))}
      <ProposalViewerModal
        opened={viewing !== null}
        onClose={() => setViewing(null)}
        config={props.config}
        base={result.base}
        alternative={viewing === null ? null : (result.alternatives[viewing] ?? null)}
        index={viewing ?? 0}
        gravity={result.environment.gravity_m_s2}
      />
      <ScenarioModal
        config={props.config}
        alternative={creating === null ? null : (result.alternatives[creating] ?? null)}
        index={creating ?? 0}
        onClose={() => setCreating(null)}
        onCreated={(c) => {
          if (creating !== null) setCreated({ ...created, [creating]: c });
          setCreating(null);
        }}
      />
    </Stack>
  );
}

function ScenarioModal(props: {
  config: Configuration;
  alternative: Alternative | null;
  index: number;
  onClose: () => void;
  onCreated: (c: Configuration) => void;
}) {
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const alt = props.alternative;
  useEffect(() => {
    if (alt) setName(`${props.config.name} · solver ${props.index + 1}`.slice(0, 200));
  }, [alt, props.config.name, props.index]);
  const create = useMutation({
    mutationFn: () =>
      api.createScenario(props.config.id, {
        name: name.trim(),
        notes: `Propuesta del solver sobre «${props.config.name}»:\n${changeLines(alt!).join("\n")}`,
        additions: alt!.additions.map((a) => ({ point: a.point, amount: a.amount })),
        moves: alt!.moves.map((m) => ({ component_id: m.component_id, shift_m: m.shift_m })),
        origin: "solver",
      }),
    onSuccess: (c) => {
      void queryClient.invalidateQueries({ queryKey: ["rov", props.config.rov_id] });
      void queryClient.invalidateQueries({ queryKey: ["rovs"] });
      notifyOk(`Escenario «${c.name}» creado en borrador.`);
      props.onCreated(c);
    },
    onError: (e) => notifyError(e),
  });
  return (
    <Modal opened={alt !== null} onClose={props.onClose} title="Crear escenario">
      {alt && (
        <Stack>
          <Text size="sm">
            Se crea una configuración nueva en borrador, copia de «{props.config.name}», con estos
            cambios. Las piezas añadidas quedan como «estimado» hasta que se monten y se pesen.
          </Text>
          <List size="sm">
            {changeLines(alt).map((line) => (
              <List.Item key={line}>{line}</List.Item>
            ))}
          </List>
          <TextInput
            label="Nombre"
            value={name}
            onChange={(e) => setName(e.currentTarget.value)}
            data-autofocus
          />
          <Group justify="flex-end">
            <Button disabled={!name.trim()} loading={create.isPending} onClick={() => create.mutate()}>
              Crear
            </Button>
          </Group>
        </Stack>
      )}
    </Modal>
  );
}
