// Medir en el taller (incremento 12): el plan de medidas de la configuración, ordenado por lo
// que reduce la incertidumbre, con un hueco para cada pesada. Pensada también para el móvil o
// una tablet junto a la báscula: lo tecleado se guarda en este navegador hasta que se guarda
// como versión nueva, y la vista previa dice al momento cuánto cambia el resultado.
import {
  Affix,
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
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Text,
  TextInput,
  Textarea,
  Title,
  Tooltip,
} from "@mantine/core";
import { useDebouncedValue, useLocalStorage } from "@mantine/hooks";
import {
  IconAlertTriangle,
  IconCheck,
  IconDeviceFloppy,
  IconEraser,
  IconPlus,
  IconPrinter,
} from "@tabler/icons-react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import {
  api,
  type Band,
  type Component,
  type PlanStep,
  type WorkshopEntry,
  type WorkshopFigures,
} from "../api/client";
import { WaterBar } from "../components/WaterBar";
import { useAuth } from "../lib/auth";
import { SOURCE_LABEL } from "../lib/labels";
import { notifyError, notifyOk } from "../lib/notify";
import { fmt } from "../lib/units";
import { useDepth, useWater } from "../lib/water";
import {
  DEFAULT_SETTINGS,
  type Draft,
  immersionVolume,
  isNum,
  toEntry,
  type Variable,
  VARIABLE_NOUN,
  VARIABLE_VERB,
  type WorkshopSettings,
} from "../lib/workshop";

/** «+0,581 ± 2,379» con la banda a 2σ. */
function band(b: Band | null | undefined, decimals: number, sign = false): string {
  if (!b) return "—";
  return `${fmt(b.nominal, decimals, { sign })} ± ${fmt(2 * b.sigma, decimals)}`;
}

const pct = (x: number) => `${fmt(100 * x, 0)} %`;

function useDrafts(configId: number) {
  return useLocalStorage<Record<string, Draft>>({
    key: `rovlab.workshop.${configId}`,
    defaultValue: {},
  });
}

export function useWorkshopSettings() {
  return useLocalStorage<WorkshopSettings>({ key: "rovlab.workshop.settings", defaultValue: DEFAULT_SETTINGS });
}

export function MeasurePage() {
  const configId = Number(useParams().configId);
  const { canEdit } = useAuth();
  const [water, setWater] = useWater();
  const [depth, setDepth] = useDepth();
  const [drafts, setDrafts] = useDrafts(configId);
  const [settings, setSettings] = useWorkshopSettings();
  const [saving, setSaving] = useState(false);

  const config = useQuery({ queryKey: ["configuration", configId], queryFn: () => api.configuration(configId) });
  const environments = useQuery({ queryKey: ["environments"], queryFn: api.environments });
  const hasComponents = (config.data?.components.length ?? 0) > 0;
  const plan = useQuery({
    queryKey: ["measurement-plan", configId, water, depth, config.data?.content_hash ?? null],
    queryFn: () => api.measurementPlan(configId, water!, depth),
    enabled: water !== null && hasComponents,
    placeholderData: keepPreviousData,
    retry: false,
  });

  const components = useMemo(
    () => new Map((config.data?.components ?? []).map((c) => [c.id, c])),
    [config.data],
  );
  /** Un grupo por componente: los pasos del plan en orden y después los añadidos a mano. */
  const groups = useMemo(() => {
    const out = new Map<number, PlanStep[]>();
    for (const s of plan.data?.steps ?? []) out.set(s.component_id, [...(out.get(s.component_id) ?? []), s]);
    for (const key of Object.keys(drafts)) {
      const id = Number(key);
      if (!out.has(id) && components.has(id)) out.set(id, []);
    }
    return [...out.entries()];
  }, [plan.data, drafts, components]);

  const entries = useMemo(
    () =>
      Object.entries(drafts)
        .filter(([id]) => components.has(Number(id)))
        .map(([id, d]) => toEntry(Number(id), d, settings))
        .filter((e): e is WorkshopEntry => e !== null),
    [drafts, settings, components],
  );
  const [debounced] = useDebouncedValue(JSON.stringify(entries), 400);
  const preview = useQuery({
    queryKey: ["workshop-preview", configId, water, depth, debounced],
    queryFn: () => api.workshopPreview(configId, JSON.parse(debounced) as WorkshopEntry[], water!, depth),
    enabled: water !== null && debounced !== "[]",
    placeholderData: keepPreviousData,
    retry: false,
  });

  if (config.isLoading) return <Loader />;
  if (!config.data) return <Alert color="red">No se ha podido cargar la configuración.</Alert>;
  const data = config.data;

  const update = (id: number, patch: Partial<Draft>) =>
    setDrafts((old) => ({ ...old, [id]: { ...(old[id] ?? {}), ...patch } }));
  const remove = (id: number) =>
    setDrafts((old) => {
      const next = { ...old };
      delete next[id];
      return next;
    });
  const notInList = data.components.filter((c) => !groups.some(([id]) => id === c.id));
  const last = plan.data?.steps.at(-1);

  return (
    <Stack gap="sm" maw={1400} mx="auto" pb={80}>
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
        <Text>Medir en taller</Text>
      </Breadcrumbs>
      <Group justify="space-between" align="flex-end">
        <div>
          <Title order={3}>Medir en taller</Title>
          <Text size="sm" c="dimmed" maw={820}>
            Lo que más reduce la incertidumbre de «{data.name}», en orden. Teclea lo que midas: se guarda en este
            navegador y la vista previa dice cuánto cambia el resultado. Al terminar, guárdalo como versión nueva; «
            {data.name}» no cambia.
          </Text>
        </div>
        <Group gap="xs">
          <Button
            size="xs"
            variant="default"
            leftSection={<IconPrinter size={14} />}
            component={Link}
            to={`/configurations/${configId}/hoja`}
          >
            Hoja para imprimir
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
      {!hasComponents && <Alert color="orange">La configuración no tiene componentes.</Alert>}
      {water === null && hasComponents && <Alert color="orange">Elige el agua para calcular el plan.</Alert>}
      {plan.error && <Alert color="red">{plan.error.message}</Alert>}

      <Grid gap="sm">
        <Grid.Col span={{ base: 12, md: 7 }}>
          <Stack gap="sm">
            {plan.data && (
              <Card withBorder p="sm">
                <Text size="sm">
                  Ahora la flotabilidad neta es <b>{band(plan.data.net_buoyancy_kg, 3, true)} kg</b>
                  {plan.data.bow_up_deg && (
                    <>
                      {" "}
                      y el cabeceo <b>{band(plan.data.bow_up_deg, 1, true)}°</b>
                    </>
                  )}
                  . El {pct(plan.data.estimated_mass_fraction)} de la masa es estimada.
                </Text>
                {last ? (
                  <Text size="sm" mt={4}>
                    Midiendo {plan.data.steps.length === 1 ? "el dato" : `los ${plan.data.steps.length} datos`} del
                    plan quedaría en <b>± {fmt(2 * last.net_sigma_after_kg, 3)} kg</b>
                    {last.pitch_sigma_after_deg !== null && (
                      <>
                        {" "}
                        y <b>± {fmt(2 * last.pitch_sigma_after_deg, 1)}°</b>
                      </>
                    )}
                    .
                  </Text>
                ) : (
                  <Text size="sm" mt={4} c="dimmed">
                    No hay nada que medir que reduzca la incertidumbre de forma apreciable.
                  </Text>
                )}
              </Card>
            )}
            <SettingsCard settings={settings} onChange={setSettings} />
            {plan.isFetching && !plan.data && <Loader size="sm" />}
            {groups.map(([id, steps], i) => {
              const c = components.get(id);
              if (!c) return null;
              return (
                <MeasureCard
                  key={id}
                  rank={steps.length ? i + 1 : null}
                  component={c}
                  steps={steps}
                  draft={drafts[id] ?? {}}
                  settings={settings}
                  onChange={(patch) => update(id, patch)}
                  onClear={() => remove(id)}
                />
              );
            })}
            {notInList.length > 0 && (
              <Select
                label="Medir otro componente"
                placeholder="Elige un componente"
                searchable
                data={notInList.map((c) => ({ value: String(c.id), label: c.name }))}
                value={null}
                onChange={(v) => v && update(Number(v), { show: ["mass"] })}
                leftSection={<IconPlus size={14} />}
              />
            )}
          </Stack>
        </Grid.Col>
        <Grid.Col span={{ base: 12, md: 5 }}>
          <div style={{ position: "sticky", top: 64 }}>
            <PreviewCard
              count={entries.length}
              preview={preview.data}
              loading={preview.isFetching}
              error={preview.error?.message ?? null}
              canSave={canEdit}
              onSave={() => setSaving(true)}
              onClear={() => setDrafts({})}
            />
          </div>
        </Grid.Col>
      </Grid>

      {entries.length > 0 && preview.data && (
        <Affix position={{ bottom: 0, left: 0, right: 0 }} hiddenFrom="md">
          <Card withBorder shadow="md" radius={0} p="xs">
            <Group justify="space-between" wrap="nowrap">
              <Text size="sm">
                {entries.length} medida{entries.length === 1 ? "" : "s"} · neta{" "}
                <b>{band(preview.data.after.net_buoyancy_kg, 3, true)} kg</b>
              </Text>
              <Button size="xs" disabled={!canEdit} onClick={() => setSaving(true)}>
                Guardar
              </Button>
            </Group>
          </Card>
        </Affix>
      )}

      <SaveModal
        opened={saving}
        configId={configId}
        defaultName={`${data.name} · pesadas ${new Date().toLocaleDateString("es-ES")}`}
        entries={entries}
        onClose={() => setSaving(false)}
        onSaved={() => setDrafts({})}
      />
    </Stack>
  );
}

function SettingsCard({
  settings,
  onChange,
}: {
  settings: WorkshopSettings;
  onChange: (s: WorkshopSettings) => void;
}) {
  return (
    <Card withBorder p="sm">
      <SimpleGrid cols={{ base: 1, xs: 3 }} spacing="sm">
        <NumberInput
          label="Precisión de la báscula (±) [g]"
          description="Es la incertidumbre de cada pesada"
          value={settings.resolutionG}
          min={0.01}
          decimalScale={2}
          decimalSeparator=","
          onChange={(v) => typeof v === "number" && v > 0 && onChange({ ...settings, resolutionG: v })}
        />
        <NumberInput
          label="Agua del cubo [kg/m³]"
          description="Para el volumen por pesada sumergida"
          value={settings.bucketRho}
          min={900}
          max={1100}
          decimalScale={1}
          decimalSeparator=","
          onChange={(v) => typeof v === "number" && v > 0 && onChange({ ...settings, bucketRho: v })}
        />
        <NumberInput
          label="Precisión de la posición (±) [mm]"
          description="Al medir el CG con el metro"
          value={settings.positionMm}
          min={0.5}
          decimalScale={1}
          decimalSeparator=","
          onChange={(v) => typeof v === "number" && v > 0 && onChange({ ...settings, positionMm: v })}
        />
      </SimpleGrid>
    </Card>
  );
}

function numberProps(value: number | null | undefined, onValue: (v: number | null) => void) {
  return {
    value: isNum(value) ? value : "",
    onChange: (v: string | number) => onValue(typeof v === "number" ? v : null),
    decimalSeparator: ",",
    inputMode: "decimal" as const,
    size: "md" as const,
  };
}

function MeasureCard({
  rank,
  component: c,
  steps,
  draft,
  settings,
  onChange,
  onClear,
}: {
  rank: number | null;
  component: Component;
  steps: PlanStep[];
  draft: Draft;
  settings: WorkshopSettings;
  onChange: (patch: Partial<Draft>) => void;
  onClear: () => void;
}) {
  const planned = steps.map((s) => s.variable);
  const shown = new Set<Variable>([...planned, ...(draft.show ?? [])]);
  const entry = toEntry(c.id, draft, settings);
  const extra = (["mass", "volume", "position"] as Variable[]).filter((v) => !shown.has(v));
  const air = isNum(draft.airG) ? draft.airG : draft.massG;
  const immersion =
    draft.volumeMode === "immersion" && isNum(air) && isNum(draft.waterG)
      ? immersionVolume(air, draft.waterG, settings.bucketRho)
      : null;

  return (
    <Card withBorder p="sm" bg={entry ? "teal.0" : undefined}>
      <Group justify="space-between" align="flex-start" wrap="nowrap">
        <div style={{ minWidth: 0, flex: 1 }}>
          <Group gap={6}>
            {rank !== null && (
              <Badge variant="filled" circle>
                {rank}
              </Badge>
            )}
            <Text fw={600}>{c.name}</Text>
            {c.quantity > 1 && (
              <Badge variant="light" color="gray">
                ×{c.quantity}: mide una unidad
              </Badge>
            )}
            {entry && <IconCheck size={16} color="var(--mantine-color-teal-7)" aria-label="medido" />}
          </Group>
          <Text size="xs" c="dimmed">
            Ahora: {fmt(c.mass_kg * 1000, 0)} g ({SOURCE_LABEL[c.mass_source].toLowerCase()}) ·{" "}
            {fmt(c.volume_m3 * 1000, 3)} L ({SOURCE_LABEL[c.volume_source].toLowerCase()}) · CG{" "}
            {c.cg_m.map((v) => fmt(v * 1000, 0)).join(", ")} mm
          </Text>
        </div>
        {entry && (
          <Button size="compact-xs" variant="subtle" color="gray" onClick={onClear}>
            Borrar
          </Button>
        )}
      </Group>
      {steps.map((s) => (
        <Text key={s.variable} size="xs" mt={4}>
          <b>{VARIABLE_VERB[s.variable]}.</b> Explica el {pct(s.net_buoyancy_share)} de la incertidumbre de la
          flotabilidad y el {pct(s.pitch_share)} de la del cabeceo. Tras medir hasta aquí: neta ±{" "}
          {fmt(2 * s.net_sigma_after_kg, 3)} kg
          {s.pitch_sigma_after_deg !== null && <>, cabeceo ± {fmt(2 * s.pitch_sigma_after_deg, 1)}°</>}.
        </Text>
      ))}

      <Stack gap="xs" mt="xs">
        {shown.has("mass") && (
          <NumberInput
            label="Masa medida en aire [g]"
            placeholder={fmt(c.mass_kg * 1000, 0)}
            min={0}
            decimalScale={1}
            {...numberProps(draft.massG, (v) => onChange({ massG: v }))}
          />
        )}
        {shown.has("volume") && (
          <Stack gap={6}>
            <SegmentedControl
              size="xs"
              value={draft.volumeMode ?? "immersion"}
              onChange={(v) => onChange({ volumeMode: v as Draft["volumeMode"] })}
              data={[
                { value: "immersion", label: "Pesada sumergida" },
                { value: "direct", label: "Volumen directo" },
              ]}
            />
            {(draft.volumeMode ?? "immersion") === "immersion" ? (
              <>
                <SimpleGrid cols={2} spacing="xs">
                  <NumberInput
                    label="Masa en aire [g]"
                    placeholder={isNum(draft.massG) ? fmt(draft.massG, 1) : fmt(c.mass_kg * 1000, 0)}
                    min={0}
                    decimalScale={1}
                    {...numberProps(draft.airG, (v) => onChange({ airG: v, volumeMode: "immersion" }))}
                  />
                  <NumberInput
                    label="Masa aparente sumergido [g]"
                    description="Negativa si flota (empuja hacia arriba)"
                    decimalScale={1}
                    allowNegative
                    {...numberProps(draft.waterG, (v) => onChange({ waterG: v, volumeMode: "immersion" }))}
                  />
                </SimpleGrid>
                {immersion !== null && (
                  <Text size="xs" c={immersion > 0 ? undefined : "red"}>
                    {immersion > 0
                      ? `Volumen desplazado: ${fmt(immersion * 1000, 3)} L (ahora ${fmt(c.volume_m3 * 1000, 3)} L)`
                      : "La masa sumergida no puede ser mayor que en aire."}
                  </Text>
                )}
              </>
            ) : (
              <NumberInput
                label="Volumen desplazado [mL]"
                placeholder={fmt(c.volume_m3 * 1e6, 0)}
                min={0}
                decimalScale={1}
                {...numberProps(draft.volumeMl, (v) => onChange({ volumeMl: v, volumeMode: "direct" }))}
              />
            )}
          </Stack>
        )}
        {shown.has("position") && (
          <SimpleGrid cols={3} spacing="xs">
            {(["x", "y", "z"] as const).map((axis, i) => (
              <NumberInput
                key={axis}
                label={`CG ${axis.toUpperCase()} [mm]`}
                placeholder={fmt(c.cg_m[i]! * 1000, 0)}
                decimalScale={1}
                allowNegative
                {...numberProps(draft[axis], (v) => onChange({ [axis]: v }))}
              />
            ))}
          </SimpleGrid>
        )}
        <TextInput
          size="xs"
          placeholder="Cómo se midió (opcional): báscula, con o sin tornillos…"
          value={draft.note ?? ""}
          onChange={(e) => onChange({ note: e.currentTarget.value })}
        />
        {extra.length > 0 && (
          <Group gap={4}>
            {extra.map((v) => (
              <Button
                key={v}
                size="compact-xs"
                variant="subtle"
                leftSection={<IconPlus size={12} />}
                onClick={() => onChange({ show: [...(draft.show ?? []), v] })}
              >
                {VARIABLE_NOUN[v]}
              </Button>
            ))}
          </Group>
        )}
      </Stack>
    </Card>
  );
}

function FigureRow({
  label,
  before,
  after,
  render,
}: {
  label: string;
  before: WorkshopFigures;
  after: WorkshopFigures;
  render: (f: WorkshopFigures) => string;
}) {
  const a = render(before);
  const b = render(after);
  return (
    <Group justify="space-between" wrap="nowrap" gap="xs">
      <Text size="sm" c="dimmed">
        {label}
      </Text>
      <Text size="sm" ta="right">
        {a === b ? (
          a
        ) : (
          <>
            <Text span c="dimmed" size="sm">
              {a}
            </Text>{" "}
            → <b>{b}</b>
          </>
        )}
      </Text>
    </Group>
  );
}

function PreviewCard({
  count,
  preview,
  loading,
  error,
  canSave,
  onSave,
  onClear,
}: {
  count: number;
  preview: import("../api/client").WorkshopPreview | undefined;
  loading: boolean;
  error: string | null;
  canSave: boolean;
  onSave: () => void;
  onClear: () => void;
}) {
  const suspicious = count > 0 ? (preview?.changes.filter((c) => c.suspicious) ?? []) : [];
  return (
    <Card withBorder p="sm">
      <Group justify="space-between" mb="xs">
        <Text size="xs" c="dimmed" tt="uppercase" fw={600}>
          Vista previa
        </Text>
        {loading && <Loader size="xs" />}
      </Group>
      {count === 0 ? (
        <Text size="sm" c="dimmed">
          Teclea alguna medida para ver cómo cambia el resultado.
        </Text>
      ) : error ? (
        <Alert color="red">{error}</Alert>
      ) : preview ? (
        <Stack gap={4}>
          <Text size="sm">
            Con {count} componente{count === 1 ? "" : "s"} medido{count === 1 ? "" : "s"}:
          </Text>
          <FigureRow
            label="Flotabilidad neta [kg]"
            before={preview.before}
            after={preview.after}
            render={(f) => band(f.net_buoyancy_kg, 3, true)}
          />
          <FigureRow
            label="Proa arriba [°]"
            before={preview.before}
            after={preview.after}
            render={(f) => band(f.bow_up_deg, 1, true)}
          />
          <FigureRow
            label="Escora a estribor [°]"
            before={preview.before}
            after={preview.after}
            render={(f) => band(f.heel_starboard_deg, 1, true)}
          />
          <FigureRow
            label="Masa total [kg]"
            before={preview.before}
            after={preview.after}
            render={(f) => fmt(f.total_mass_kg, 3)}
          />
          <FigureRow
            label="BG [mm]"
            before={preview.before}
            after={preview.after}
            render={(f) => fmt(f.bg_m * 1000, 1)}
          />
          <FigureRow
            label="Masa estimada"
            before={preview.before}
            after={preview.after}
            render={(f) => pct(f.estimated_mass_fraction)}
          />
          <Text size="xs" c="dimmed">
            ± a 2σ, con {preview.samples} muestras de Monte Carlo.
          </Text>
          {suspicious.length > 0 && (
            <Alert color="orange" icon={<IconAlertTriangle size={16} />} p="xs" mt={4}>
              <List size="xs">
                {suspicious.map((c) => (
                  <List.Item key={`${c.component_id}-${c.variable}`}>
                    {c.variable === "position"
                      ? `${c.name}: el CG se mueve ${fmt(c.after * 1000, 0)} mm.`
                      : `${c.name}: la ${VARIABLE_NOUN[c.variable]} pasa de ${
                          c.variable === "mass" ? `${fmt(c.before * 1000, 0)} g` : `${fmt(c.before * 1000, 3)} L`
                        } a ${c.variable === "mass" ? `${fmt(c.after * 1000, 0)} g` : `${fmt(c.after * 1000, 3)} L`}.`}{" "}
                    ¿Está bien tecleado?
                  </List.Item>
                ))}
              </List>
            </Alert>
          )}
        </Stack>
      ) : (
        <Loader size="sm" />
      )}
      <Group mt="sm" gap="xs">
        <Tooltip label="Con el rol de solo consulta no se pueden guardar versiones" disabled={canSave}>
          <Button
            size="xs"
            leftSection={<IconDeviceFloppy size={14} />}
            disabled={!canSave || count === 0}
            onClick={onSave}
          >
            Guardar como versión nueva
          </Button>
        </Tooltip>
        <Button
          size="xs"
          variant="default"
          leftSection={<IconEraser size={14} />}
          disabled={count === 0}
          onClick={onClear}
        >
          Borrar lo tecleado
        </Button>
      </Group>
    </Card>
  );
}

function SaveModal({
  opened,
  configId,
  defaultName,
  entries,
  onClose,
  onSaved,
}: {
  opened: boolean;
  configId: number;
  defaultName: string;
  entries: WorkshopEntry[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [notes, setNotes] = useState("");
  const save = useMutation({
    mutationFn: () => api.applyWorkshop(configId, { name: name.trim() || defaultName, notes, entries }),
    onSuccess: (child) => {
      onSaved();
      onClose();
      void queryClient.invalidateQueries({ queryKey: ["rov", child.rov_id] });
      notifyOk(`Versión «${child.name}» creada con ${entries.length} medida${entries.length === 1 ? "" : "s"}.`);
      navigate(`/configurations/${child.id}`);
    },
    onError: (e) => notifyError(e),
  });
  return (
    <Modal opened={opened} onClose={onClose} title="Guardar como versión nueva">
      <Stack gap="sm">
        <Text size="sm">
          Se crea un borrador derivado con {entries.length} componente{entries.length === 1 ? "" : "s"} medido
          {entries.length === 1 ? "" : "s"}: sus datos pasan a «medido», con la precisión indicada, y en sus notas
          queda cuándo, quién y cómo se midió.
        </Text>
        <TextInput label="Nombre" placeholder={defaultName} value={name} onChange={(e) => setName(e.currentTarget.value)} />
        <Textarea label="Notas" autosize minRows={2} value={notes} onChange={(e) => setNotes(e.currentTarget.value)} />
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>
            Cancelar
          </Button>
          <Button loading={save.isPending} onClick={() => save.mutate()}>
            Crear versión
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
