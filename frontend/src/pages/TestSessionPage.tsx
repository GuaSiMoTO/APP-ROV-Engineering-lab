// Ensayo de una configuración: mediciones guiadas (P1–P4), modelo frente a medido y
// diagnóstico de dónde está la discrepancia (identificación inversa).
import {
  ActionIcon,
  Alert,
  Anchor,
  Badge,
  Breadcrumbs,
  Button,
  Card,
  Checkbox,
  Grid,
  Group,
  List,
  Loader,
  Menu,
  Modal,
  NumberInput,
  Stack,
  Table,
  Text,
  Textarea,
  TextInput,
  Title,
  Tooltip,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import {
  IconChevronDown,
  IconFileText,
  IconFlask,
  IconPaperclip,
  IconUpload,
  IconLock,
  IconPencil,
  IconPlus,
  IconTrash,
} from "@tabler/icons-react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import {
  api,
  type AddedItem,
  type Analysis,
  type AnalysisAdjustment,
  type AnalysisComparison,
  type Measurement,
  type MeasurementData,
  type MeasurementKind,
  type TestSession,
  type TestSessionIn,
} from "../api/client";
import { Num } from "../components/Num";
import { ReportModal } from "../components/ReportModal";
import { useAuth } from "../lib/auth";
import { notifyError, notifyOk } from "../lib/notify";
import { fmt } from "../lib/units";

const LEAD = 11340;
const dateFmt = new Intl.DateTimeFormat("es-ES", { dateStyle: "medium", timeStyle: "short" });

/** Protocolos de spec §5.3: título e instrucciones para el formulario guiado. */
export const KINDS: Record<MeasurementKind, { code: string; title: string; help: string }> = {
  air_weight: {
    code: "P1",
    title: "Pesada en aire",
    help: "El ROV completo, en la configuración exacta del ensayo, sobre una báscula.",
  },
  supports: {
    code: "P1",
    title: "Pesada en apoyos (CG horizontal)",
    help:
      "El ROV sobre 2 o 3 básculas. Anota la posición de cada apoyo en el marco del ROV " +
      "(X proa, Y babor, en mm). Separa los apoyos en X para obtener CG x, y en Y para CG y.",
  },
  submerged: {
    code: "P2",
    title: "Pesada sumergida (flotabilidad y volumen)",
    help:
      "Colgado de una célula de carga, totalmente sumergido y sin aire atrapado (sacúdelo). " +
      "Lectura positiva si tira hacia abajo. Si flota, cuélgale un sumidero de masa conocida.",
  },
  attitude: {
    code: "P3",
    title: "Actitud en reposo",
    help:
      "Sumergido y en reposo, lo más neutro posible. Lee cabeceo y escora con la IMU del ROV o " +
      "un inclinómetro, al menos 3 veces. Anota los pesos que añadas para neutralizarlo.",
  },
  inclining: {
    code: "P4",
    title: "Inclinación con masa conocida (BG)",
    help:
      "Con el ROV sumergido, mueve una masa conocida en X (hacia proa +, hacia popa −) y lee " +
      "el cabeceo en cada posición. Usa al menos tres posiciones, en ambos sentidos.",
  },
};

function defaultData(kind: MeasurementKind): MeasurementData {
  switch (kind) {
    case "air_weight":
      return { kind, mass_kg: 0, sigma_kg: 0.01 };
    case "supports":
      return {
        kind,
        supports: [
          { reading_kg: 0, x_m: 0.2, y_m: 0 },
          { reading_kg: 0, x_m: -0.2, y_m: 0 },
        ],
        sigma_kg: 0.01,
        position_sigma_m: 0.002,
      };
    case "submerged":
      return { kind, reading_kg: 0, sigma_kg: 0.005, sinker_mass_kg: 0, sinker_volume_m3: 0, sinker_sigma_kg: 0 };
    case "attitude":
      return { kind, readings: [{ pitch_deg: 0, roll_deg: 0 }], sigma_deg: 0.5, added: [] };
    case "inclining":
      return {
        kind,
        mass_kg: 0.5,
        position_m: [0, 0, 0],
        volume_m3: 0,
        readings: [
          { shift_m: -0.1, pitch_deg: 0 },
          { shift_m: 0, pitch_deg: 0 },
          { shift_m: 0.1, pitch_deg: 0 },
        ],
        sigma_deg: 0.2,
        shift_sigma_m: 0.002,
        added: [],
      };
  }
}

export function summaryOf(d: MeasurementData): string {
  switch (d.kind) {
    case "air_weight":
      return `${fmt(d.mass_kg, 3)} kg ± ${fmt(d.sigma_kg * 1000, 0)} g`;
    case "supports": {
      const total = d.supports.reduce((a, s) => a + s.reading_kg, 0);
      return `${d.supports.length} apoyos, ${fmt(total, 3)} kg en total`;
    }
    case "submerged":
      return (
        `célula ${fmt(d.reading_kg, 3, { sign: true })} kg` +
        (d.sinker_mass_kg ? ` · sumidero ${fmt(d.sinker_mass_kg, 3)} kg` : "")
      );
    case "attitude": {
      const n = d.readings.length;
      const p = d.readings.reduce((a, r) => a + r.pitch_deg, 0) / n;
      const r = d.readings.reduce((a, x) => a + x.roll_deg, 0) / n;
      const added = d.added?.length ? ` · ${d.added.length} peso(s) añadido(s)` : "";
      return `${n} lectura${n > 1 ? "s" : ""}: cabeceo ${fmt(p, 1, { sign: true })}°, escora ${fmt(r, 1, { sign: true })}°${added}`;
    }
    case "inclining":
      return `${fmt(d.mass_kg, 3)} kg en ${d.readings.length} posiciones`;
  }
}

export function TestSessionPage() {
  const sessionId = Number(useParams().sessionId);
  const { canEdit } = useAuth();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const key = ["test-session", sessionId] as const;
  const session = useQuery({ queryKey: key, queryFn: () => api.testSession(sessionId) });
  const [editing, setEditing] = useState<{ kind: MeasurementKind; measurement?: Measurement } | null>(null);
  const [metaOpen, metaHandlers] = useDisclosure(false);
  const [reportOpen, reportHandlers] = useDisclosure(false);
  const [tolNet, setTolNet] = useState(0.2);
  const [tolPitch, setTolPitch] = useState(1);

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: key });
    void queryClient.invalidateQueries({ queryKey: ["analysis", sessionId] });
    void queryClient.invalidateQueries({ queryKey: ["rov-tests"] });
  };
  const removeMeasurement = useMutation({
    mutationFn: (id: number) => api.deleteMeasurement(sessionId, id),
    onSuccess: refresh,
    onError: (e) => notifyError(e),
  });
  const removeSession = useMutation({
    mutationFn: () => api.deleteTestSession(sessionId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["rov-tests"] });
      navigate(`/rovs/${session.data!.rov_id}`);
    },
    onError: (e) => notifyError(e),
  });

  if (session.isLoading) return <Loader />;
  if (session.error) return <Alert color="red">{session.error.message}</Alert>;
  const s = session.data!;

  return (
    <Stack gap="sm" maw={1500} mx="auto">
      <Breadcrumbs>
        <Anchor component={Link} to="/">
          ROV
        </Anchor>
        <Anchor component={Link} to={`/rovs/${s.rov_id}`}>
          {s.rov_code}
        </Anchor>
        <Text>Ensayo</Text>
      </Breadcrumbs>
      <Group justify="space-between" align="flex-start">
        <div>
          <Group gap="xs">
            <IconFlask size={22} />
            <Title order={3}>{s.name}</Title>
            <ValidationBadge within={s.within_tolerance} />
          </Group>
          <Text size="sm" c="dimmed">
            {dateFmt.format(new Date(s.performed_at))}
            {s.operator && ` · ${s.operator}`}
            {s.location && ` · ${s.location}`} · agua {fmt(s.water_density_kg_m3, 1)} kg/m³
            {s.water_temperature_c !== null && s.water_temperature_c !== undefined && ` a ${fmt(s.water_temperature_c, 1)} °C`}
          </Text>
          <Text size="sm">
            <IconLock size={12} /> Configuración ensayada:{" "}
            <Anchor component={Link} to={`/configurations/${s.configuration_id}`}>
              {s.configuration_name}
            </Anchor>{" "}
            <Text span size="xs" c="dimmed">
              (congelada · huella {s.content_hash.slice(0, 12)})
            </Text>
          </Text>
          {s.notes && (
            <Text size="sm" c="dimmed" mt={4}>
              {s.notes}
            </Text>
          )}
        </div>
        {canEdit && (
          <Group gap="xs">
            <Menu position="bottom-end">
              <Menu.Target>
                <Button size="xs" leftSection={<IconPlus size={14} />} rightSection={<IconChevronDown size={14} />}>
                  Añadir medición
                </Button>
              </Menu.Target>
              <Menu.Dropdown>
                {(Object.keys(KINDS) as MeasurementKind[]).map((k) => (
                  <Menu.Item key={k} onClick={() => setEditing({ kind: k })}>
                    {KINDS[k].code} · {KINDS[k].title}
                  </Menu.Item>
                ))}
              </Menu.Dropdown>
            </Menu>
            <Button size="xs" variant="default" leftSection={<IconPencil size={14} />} onClick={metaHandlers.open}>
              Datos del ensayo
            </Button>
            <Button
              size="xs"
              variant="default"
              leftSection={<IconFileText size={14} />}
              disabled={s.measurements.length === 0}
              onClick={reportHandlers.open}
            >
              Informe
            </Button>
            <Button
              size="xs"
              variant="subtle"
              color="red"
              leftSection={<IconTrash size={14} />}
              onClick={() => {
                if (window.confirm(`¿Borrar el ensayo «${s.name}» y sus mediciones? La configuración sigue congelada.`)) {
                  removeSession.mutate();
                }
              }}
            >
              Borrar
            </Button>
          </Group>
        )}
      </Group>

      <Grid gap="sm">
        <Grid.Col span={{ base: 12, lg: 5 }}>
          <Stack gap="sm">
            {s.measurements.length === 0 && (
              <Alert color="blue">
                Añade las mediciones del ensayo. Con P1 (pesada en aire) y P2 (pesada sumergida) ya
                se compara la flotabilidad; P3 compara el cabeceo y la escora.
              </Alert>
            )}
            {s.measurements.map((m) => (
              <Card key={m.id} withBorder p="sm">
                <Group justify="space-between" wrap="nowrap">
                  <div>
                    <Text size="sm" fw={600}>
                      {KINDS[m.data.kind].code} · {KINDS[m.data.kind].title}
                    </Text>
                    <Text size="sm" className="num">
                      {summaryOf(m.data)}
                    </Text>
                    {(m.instrument || m.notes) && (
                      <Text size="xs" c="dimmed">
                        {[m.instrument, m.notes].filter(Boolean).join(" · ")}
                      </Text>
                    )}
                  </div>
                  {canEdit && (
                    <Group gap={2} wrap="nowrap">
                      <ActionIcon variant="subtle" aria-label="Editar medición" onClick={() => setEditing({ kind: m.data.kind, measurement: m })}>
                        <IconPencil size={14} />
                      </ActionIcon>
                      <ActionIcon
                        variant="subtle"
                        color="red"
                        aria-label="Borrar medición"
                        onClick={() => window.confirm("¿Borrar esta medición?") && removeMeasurement.mutate(m.id)}
                      >
                        <IconTrash size={14} />
                      </ActionIcon>
                    </Group>
                  )}
                </Group>
              </Card>
            ))}
            <AttachmentsCard session={s} canEdit={canEdit} onChanged={refresh} />
          </Stack>
        </Grid.Col>
        <Grid.Col span={{ base: 12, lg: 7 }}>
          {s.measurements.length > 0 && (
            <AnalysisPanel
              session={s}
              canEdit={canEdit}
              tolNet={tolNet}
              tolPitch={tolPitch}
              onTolNet={setTolNet}
              onTolPitch={setTolPitch}
            />
          )}
        </Grid.Col>
      </Grid>

      {editing && (
        <MeasurementModal
          sessionId={sessionId}
          kind={editing.kind}
          measurement={editing.measurement}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            refresh();
          }}
        />
      )}
      <ReportModal
        opened={reportOpen}
        onClose={reportHandlers.close}
        defaultTitle={`Ensayo ${s.name}`}
        description={`Ensayo «${s.name}» sobre «${s.configuration_name}»: mediciones, fotos, modelo frente a medido y correcciones, con tolerancias de ${fmt(tolNet, 2)} kg y ${fmt(tolPitch, 1)}°.`}
        onCreate={(title, notes) =>
          api.testSessionReport(sessionId, { title, notes, tol_net_kg: tolNet, tol_pitch_deg: tolPitch })
        }
      />
      <SessionModal
        opened={metaOpen}
        onClose={metaHandlers.close}
        initial={s}
        title="Datos del ensayo"
        onSubmit={(body) =>
          api.updateTestSession(sessionId, body).then(() => {
            refresh();
            metaHandlers.close();
          })
        }
      />
    </Stack>
  );
}

export function ValidationBadge({ within }: { within: boolean | null | undefined }) {
  if (within === null || within === undefined) return null;
  return within ? (
    <Badge color="green" variant="light">
      dentro de tolerancia
    </Badge>
  ) : (
    <Badge color="orange" variant="light">
      fuera de tolerancia
    </Badge>
  );
}

// --- datos generales del ensayo -------------------------------------------------------------------

function toLocalInput(iso: string): string {
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function SessionModal(props: {
  opened: boolean;
  onClose: () => void;
  title: string;
  initial?: TestSession;
  warning?: string;
  submitLabel?: string;
  onSubmit: (body: TestSessionIn) => Promise<unknown>;
}) {
  const [form, setForm] = useState<TestSessionIn>(() => blank());
  const [busy, setBusy] = useState(false);
  function blank(): TestSessionIn {
    return {
      name: "",
      performed_at: new Date().toISOString(),
      operator: "",
      location: "",
      water_density_kg_m3: 998.2,
      water_density_sigma_kg_m3: null,
      water_temperature_c: null,
      notes: "",
    };
  }
  useEffect(() => {
    if (!props.opened) return;
    const i = props.initial;
    setForm(
      i
        ? {
            name: i.name,
            performed_at: i.performed_at,
            operator: i.operator,
            location: i.location,
            water_density_kg_m3: i.water_density_kg_m3,
            water_density_sigma_kg_m3: i.water_density_sigma_kg_m3,
            water_temperature_c: i.water_temperature_c,
            notes: i.notes,
          }
        : blank(),
    );
  }, [props.opened, props.initial]);
  const set = (patch: Partial<TestSessionIn>) => setForm({ ...form, ...patch });
  return (
    <Modal opened={props.opened} onClose={props.onClose} title={props.title} size="lg">
      <Stack gap="xs">
        {props.warning && (
          <Alert color="yellow" icon={<IconLock size={16} />} p="xs">
            {props.warning}
          </Alert>
        )}
        <TextInput label="Nombre" placeholder="p. ej. Tanque taller, 1.ª inmersión" value={form.name} onChange={(e) => set({ name: e.currentTarget.value })} data-autofocus />
        <Group grow>
          <TextInput
            label="Fecha y hora"
            type="datetime-local"
            value={toLocalInput(form.performed_at)}
            onChange={(e) => e.currentTarget.value && set({ performed_at: new Date(e.currentTarget.value).toISOString() })}
          />
          <TextInput label="Operador" value={form.operator ?? ""} onChange={(e) => set({ operator: e.currentTarget.value })} />
        </Group>
        <TextInput label="Lugar" placeholder="tanque, piscina, puerto…" value={form.location ?? ""} onChange={(e) => set({ location: e.currentTarget.value })} />
        <Group grow>
          <NumberInput
            label="Densidad del agua [kg/m³]"
            description="Medida con densímetro si es posible"
            decimalSeparator=","
            min={900}
            max={1100}
            value={form.water_density_kg_m3}
            onChange={(v) => typeof v === "number" && set({ water_density_kg_m3: v })}
          />
          <NumberInput
            label="Temperatura [°C]"
            description="Opcional"
            decimalSeparator=","
            value={form.water_temperature_c ?? ""}
            onChange={(v) => set({ water_temperature_c: typeof v === "number" ? v : null })}
          />
        </Group>
        <Textarea label="Notas" autosize minRows={2} value={form.notes ?? ""} onChange={(e) => set({ notes: e.currentTarget.value })} />
        <Group justify="flex-end">
          <Button
            disabled={!form.name.trim()}
            loading={busy}
            onClick={() => {
              setBusy(true);
              props
                .onSubmit({ ...form, name: form.name.trim() })
                .catch((e: unknown) => notifyError(e))
                .finally(() => setBusy(false));
            }}
          >
            {props.submitLabel ?? "Guardar"}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}

// --- formularios de medición -------------------------------------------------------------------

function Rows<T>(props: {
  rows: T[];
  min: number;
  max: number;
  header: string[];
  render: (row: T, set: (patch: Partial<T>) => void) => React.ReactNode[];
  onChange: (rows: T[]) => void;
  blank: () => T;
  addLabel: string;
}) {
  return (
    <Stack gap={4}>
      <Table verticalSpacing={2} horizontalSpacing={4}>
        <Table.Thead>
          <Table.Tr>
            {props.header.map((h) => (
              <Table.Th key={h}>
                <Text size="xs" fw={600}>
                  {h}
                </Text>
              </Table.Th>
            ))}
            <Table.Th />
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {props.rows.map((row, i) => (
            <Table.Tr key={i}>
              {props
                .render(row, (patch) => props.onChange(props.rows.map((r, k) => (k === i ? { ...r, ...patch } : r))))
                .map((cell, c) => (
                  <Table.Td key={c}>{cell}</Table.Td>
                ))}
              <Table.Td>
                <ActionIcon
                  variant="subtle"
                  color="red"
                  aria-label="Quitar fila"
                  disabled={props.rows.length <= props.min}
                  onClick={() => props.onChange(props.rows.filter((_, k) => k !== i))}
                >
                  <IconTrash size={14} />
                </ActionIcon>
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
      <Group>
        <Button
          size="compact-xs"
          variant="subtle"
          leftSection={<IconPlus size={12} />}
          disabled={props.rows.length >= props.max}
          onClick={() => props.onChange([...props.rows, props.blank()])}
        >
          {props.addLabel}
        </Button>
      </Group>
    </Stack>
  );
}

function AddedItems(props: { items: AddedItem[]; onChange: (items: AddedItem[]) => void }) {
  return (
    <Stack gap={2}>
      <Text size="sm" fw={500}>
        Pesos o flotadores añadidos solo para el ensayo
      </Text>
      <Text size="xs" c="dimmed">
        Cuentan en el modelo de este estado. Volumen de un plomo: masa / 11,34 (L por kg).
      </Text>
      <Rows
        rows={props.items}
        min={0}
        max={10}
        header={["Nombre", "Masa [kg]", "Volumen [L]", "X · Y · Z [mm]"]}
        blank={(): AddedItem => ({ name: "plomo", mass_kg: 0.1, volume_m3: 0.1 / LEAD, position_m: [0, 0, 0] })}
        addLabel="Añadir peso"
        onChange={props.onChange}
        render={(a, set) => [
          <TextInput key="n" size="xs" w={110} value={a.name ?? ""} onChange={(e) => set({ name: e.currentTarget.value })} />,
          <Num key="m" factor={1} w={70} value={a.mass_kg} onChange={(v) => set({ mass_kg: v ?? 0 })} />,
          <Num key="v" factor={1000} w={70} value={a.volume_m3 ?? 0} onChange={(v) => set({ volume_m3: v ?? 0 })} />,
          <Group key="p" gap={2} wrap="nowrap">
            {[0, 1, 2].map((axis) => (
              <Num
                key={axis}
                factor={1000}
                decimals={0}
                w={58}
                value={a.position_m[axis]}
                onChange={(v) => {
                  const p: [number, number, number] = [...a.position_m];
                  p[axis] = v ?? 0;
                  set({ position_m: p });
                }}
              />
            ))}
          </Group>,
        ]}
      />
    </Stack>
  );
}

function MeasurementModal(props: {
  sessionId: number;
  kind: MeasurementKind;
  measurement?: Measurement;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [data, setData] = useState<MeasurementData>(() => props.measurement?.data ?? defaultData(props.kind));
  const [instrument, setInstrument] = useState(props.measurement?.instrument ?? "");
  const [notes, setNotes] = useState(props.measurement?.notes ?? "");
  const [sinkerDensity, setSinkerDensity] = useState(() => {
    const d = props.measurement?.data;
    return d?.kind === "submerged" && d.sinker_volume_m3 && d.sinker_mass_kg ? d.sinker_mass_kg / d.sinker_volume_m3 : LEAD;
  });
  const save = useMutation({
    mutationFn: () =>
      props.measurement
        ? api.updateMeasurement(props.sessionId, props.measurement.id, { data, instrument, notes })
        : api.addMeasurement(props.sessionId, { data, instrument, notes }),
    onSuccess: () => {
      notifyOk("Medición guardada.");
      props.onSaved();
    },
    onError: (e) => notifyError(e),
  });
  const info = KINDS[props.kind];
  const patch = (p: Partial<MeasurementData>) => setData({ ...data, ...p } as MeasurementData);

  return (
    <Modal opened onClose={props.onClose} title={`${info.code} · ${info.title}`} size="xl">
      <Stack gap="sm">
        <Alert color="blue" p="xs">
          <Text size="sm">{info.help}</Text>
        </Alert>
        {data.kind === "air_weight" && (
          <Group>
            <Num label="Masa [kg]" w={140} factor={1} value={data.mass_kg} onChange={(v) => patch({ mass_kg: v ?? 0 })} />
            <Num label="σ de la báscula [g]" w={140} factor={1000} decimals={1} value={data.sigma_kg} onChange={(v) => patch({ sigma_kg: v ?? 0 })} />
          </Group>
        )}
        {data.kind === "supports" && (
          <>
            <Rows
              rows={data.supports}
              min={2}
              max={6}
              header={["Lectura [kg]", "X [mm]", "Y [mm]"]}
              blank={() => ({ reading_kg: 0, x_m: 0, y_m: 0 })}
              addLabel="Añadir apoyo"
              onChange={(supports) => patch({ supports })}
              render={(r, set) => [
                <Num key="r" factor={1} w={90} value={r.reading_kg} onChange={(v) => set({ reading_kg: v ?? 0 })} />,
                <Num key="x" factor={1000} decimals={0} w={80} value={r.x_m} onChange={(v) => set({ x_m: v ?? 0 })} />,
                <Num key="y" factor={1000} decimals={0} w={80} value={r.y_m ?? 0} onChange={(v) => set({ y_m: v ?? 0 })} />,
              ]}
            />
            <Group>
              <Num label="σ de cada báscula [g]" w={150} factor={1000} decimals={1} value={data.sigma_kg} onChange={(v) => patch({ sigma_kg: v ?? 0 })} />
              <Num label="σ de las posiciones [mm]" w={150} factor={1000} decimals={1} value={data.position_sigma_m} onChange={(v) => patch({ position_sigma_m: v ?? 0 })} />
            </Group>
          </>
        )}
        {data.kind === "submerged" && (
          <>
            <Group>
              <Num label="Lectura de la célula [kg]" w={170} factor={1} value={data.reading_kg} onChange={(v) => patch({ reading_kg: v ?? 0 })} />
              <Num label="σ de la célula [g]" w={140} factor={1000} decimals={1} value={data.sigma_kg} onChange={(v) => patch({ sigma_kg: v ?? 0 })} />
            </Group>
            <Text size="sm" fw={500}>
              Sumidero (si el ROV flota)
            </Text>
            <Group>
              <Num
                label="Masa [kg]"
                w={120}
                factor={1}
                value={data.sinker_mass_kg}
                onChange={(v) => patch({ sinker_mass_kg: v ?? 0, sinker_volume_m3: (v ?? 0) / sinkerDensity })}
              />
              <Num
                label="Densidad [kg/m³]"
                w={130}
                factor={1}
                decimals={0}
                value={sinkerDensity}
                onChange={(v) => {
                  const rho = v && v > 0 ? v : LEAD;
                  setSinkerDensity(rho);
                  patch({ sinker_volume_m3: (data.sinker_mass_kg ?? 0) / rho });
                }}
              />
              <Num label="σ [g]" w={90} factor={1000} decimals={1} value={data.sinker_sigma_kg} onChange={(v) => patch({ sinker_sigma_kg: v ?? 0 })} />
            </Group>
            <Text size="xs" c="dimmed">
              Flotabilidad neta medida = sumidero en agua − lectura. Con la masa en aire (P1) da también el volumen.
            </Text>
          </>
        )}
        {data.kind === "attitude" && (
          <>
            <Rows
              rows={data.readings}
              min={1}
              max={20}
              header={["Cabeceo [°] (+ proa arriba)", "Escora [°] (+ a estribor)"]}
              blank={() => ({ pitch_deg: 0, roll_deg: 0 })}
              addLabel="Añadir lectura"
              onChange={(readings) => patch({ readings })}
              render={(r, set) => [
                <Num key="p" factor={1} decimals={2} w={110} value={r.pitch_deg} onChange={(v) => set({ pitch_deg: v ?? 0 })} />,
                <Num key="r" factor={1} decimals={2} w={110} value={r.roll_deg} onChange={(v) => set({ roll_deg: v ?? 0 })} />,
              ]}
            />
            <Num label="σ del instrumento [°]" w={150} factor={1} decimals={2} value={data.sigma_deg} onChange={(v) => patch({ sigma_deg: v ?? 0 })} />
            <AddedItems items={data.added ?? []} onChange={(added) => patch({ added })} />
          </>
        )}
        {data.kind === "inclining" && (
          <>
            <Group align="flex-end">
              <Num label="Masa que se mueve [kg]" w={160} factor={1} value={data.mass_kg} onChange={(v) => patch({ mass_kg: v ?? 0 })} />
              <Text size="sm">Posición de referencia X · Y · Z [mm]</Text>
              {[0, 1, 2].map((axis) => (
                <Num
                  key={axis}
                  factor={1000}
                  decimals={0}
                  w={70}
                  value={data.position_m[axis]}
                  onChange={(v) => {
                    const p: [number, number, number] = [...data.position_m];
                    p[axis] = v ?? 0;
                    patch({ position_m: p });
                  }}
                />
              ))}
            </Group>
            <Rows
              rows={data.readings}
              min={2}
              max={20}
              header={["Desplazamiento en X [mm] (+ a proa)", "Cabeceo [°]"]}
              blank={() => ({ shift_m: 0, pitch_deg: 0 })}
              addLabel="Añadir posición"
              onChange={(readings) => patch({ readings })}
              render={(r, set) => [
                <Num key="s" factor={1000} decimals={0} w={110} value={r.shift_m} onChange={(v) => set({ shift_m: v ?? 0 })} />,
                <Num key="p" factor={1} decimals={2} w={110} value={r.pitch_deg} onChange={(v) => set({ pitch_deg: v ?? 0 })} />,
              ]}
            />
            <Group>
              <Num label="σ de cada lectura [°]" w={150} factor={1} decimals={2} value={data.sigma_deg} onChange={(v) => patch({ sigma_deg: v ?? 0 })} />
              <Num label="σ del desplazamiento [mm]" w={170} factor={1000} decimals={1} value={data.shift_sigma_m} onChange={(v) => patch({ shift_sigma_m: v ?? 0 })} />
            </Group>
            <AddedItems items={data.added ?? []} onChange={(added) => patch({ added })} />
          </>
        )}
        <Group grow>
          <TextInput label="Instrumento" placeholder="báscula, célula, IMU…" value={instrument} onChange={(e) => setInstrument(e.currentTarget.value)} />
          <TextInput label="Notas" value={notes} onChange={(e) => setNotes(e.currentTarget.value)} />
        </Group>
        <Group justify="flex-end">
          <Button loading={save.isPending} onClick={() => save.mutate()}>
            Guardar
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}

// --- análisis ------------------------------------------------------------------------------------

function show(value: number, unit: string): { text: string; unit: string } {
  if (unit === "m") return { text: fmt(value * 1000, 1), unit: "mm" };
  if (unit === "m³") return { text: fmt(value * 1000, 3), unit: "L" };
  if (unit === "°") return { text: fmt(value, 2), unit: "°" };
  return { text: fmt(value, 3), unit };
}

function signed(value: number, unit: string): string {
  const scaled = unit === "m" || unit === "m³" ? value * 1000 : value;
  const decimals = unit === "m" ? 1 : unit === "°" ? 2 : 3;
  return fmt(scaled, decimals, { sign: true });
}

export const VARIABLE_LABEL: Record<AnalysisAdjustment["variable"], string> = {
  mass: "masa",
  volume: "volumen",
  x: "posición X",
  y: "posición Y",
  z: "posición Z",
};

export function adjustmentValue(a: AnalysisAdjustment, value: number, sign = false): string {
  if (a.variable === "mass") return `${fmt(value, 3, { sign })} kg`;
  if (a.variable === "volume") return `${fmt(value * 1000, 3, { sign })} L`;
  return `${fmt(value * 1000, 1, { sign })} mm`;
}

function AnalysisPanel(props: {
  session: TestSession;
  canEdit: boolean;
  tolNet: number;
  tolPitch: number;
  onTolNet: (v: number) => void;
  onTolPitch: (v: number) => void;
}) {
  const { session, canEdit, tolNet, tolPitch } = props;
  const setTolNet = props.onTolNet;
  const setTolPitch = props.onTolPitch;
  const analysis = useQuery({
    queryKey: ["analysis", session.id, tolNet, tolPitch, session.measurements.length],
    queryFn: () => api.analysis(session.id, tolNet, tolPitch),
    placeholderData: keepPreviousData,
    retry: false,
  });
  if (analysis.isLoading) return <Loader />;
  if (analysis.error) return <Alert color="red">{analysis.error.message}</Alert>;
  const a = analysis.data!;
  return (
    <Stack gap="sm">
      <Card withBorder p="sm">
        <Group justify="space-between" align="flex-end">
          <Title order={5}>Modelo frente a medido</Title>
          <Group gap="xs" align="flex-end">
            <Tooltip label="Criterio de validación (spec §5.4); lo fija el experto" withArrow>
              <NumberInput size="xs" w={140} label="Tolerancia flot. [kg]" decimalSeparator="," min={0.01} step={0.05} value={tolNet} onChange={(v) => typeof v === "number" && v > 0 && setTolNet(v)} />
            </Tooltip>
            <NumberInput size="xs" w={140} label="Tolerancia cabeceo [°]" decimalSeparator="," min={0.1} step={0.5} value={tolPitch} onChange={(v) => typeof v === "number" && v > 0 && setTolPitch(v)} />
            <ValidationBadge within={a.validation.within} />
          </Group>
        </Group>
        <List size="sm" spacing={2} mt="xs" mb="xs">
          {a.diagnosis.map((line) => (
            <List.Item key={line}>{line}</List.Item>
          ))}
        </List>
        <ComparisonTable rows={a.comparisons} />
        <Text size="xs" c="dimmed" mt={4}>
          σ del modelo: la de los datos de los componentes (como en Monte Carlo). Significativo:
          más de 2σ combinadas. «Con correcciones»: lo que predice el modelo con las correcciones
          más probables. {a.environment.name}: ρ = {fmt(a.environment.water_density_kg_m3, 1)} kg/m³.
        </Text>
      </Card>
      {a.adjustments.length > 0 && <AdjustmentsCard session={session} analysis={a} canEdit={canEdit} />}
    </Stack>
  );
}

export function ComparisonTable({ rows }: { rows: AnalysisComparison[] }) {
  return (
    <Table verticalSpacing={4} className="num" striped>
      <Table.Thead>
        <Table.Tr>
          <Table.Th>Magnitud</Table.Th>
          <Table.Th ta="right">Medido</Table.Th>
          <Table.Th ta="right">Modelo</Table.Th>
          <Table.Th ta="right">Diferencia</Table.Th>
          <Table.Th ta="right">Con correcciones</Table.Th>
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {rows.map((c, i) => {
          const m = show(c.measured, c.unit);
          const ms = show(c.measured_sigma, c.unit);
          const mo = show(c.model, c.unit);
          const mos = show(c.model_sigma, c.unit);
          const adj = show(c.adjusted_model, c.unit);
          return (
            <Table.Tr key={i}>
              <Table.Td>
                <Text size="sm">
                  {c.label} [{m.unit}]
                </Text>
                {(c.derived || c.with_added_items) && (
                  <Text size="xs" c="dimmed">
                    {c.derived ? "derivada de P1 y P2" : "con los pesos del ensayo"}
                  </Text>
                )}
              </Table.Td>
              <Table.Td ta="right">
                {m.text}{" "}
                <Text span size="xs" c="dimmed">
                  ± {ms.text}
                </Text>
              </Table.Td>
              <Table.Td ta="right">
                {mo.text}{" "}
                <Text span size="xs" c="dimmed">
                  ± {mos.text}
                </Text>
              </Table.Td>
              <Table.Td ta="right">
                <Group gap={4} justify="flex-end" wrap="nowrap">
                  <Text size="sm" fw={c.significant ? 700 : 400} c={c.significant ? "red.8" : undefined}>
                    {signed(c.difference, c.unit)}
                  </Text>
                  <Badge size="xs" variant="light" tt="none" color={c.significant ? "red" : "gray"}>
                    {fmt(Math.abs(c.z), 1)}σ
                  </Badge>
                </Group>
              </Table.Td>
              <Table.Td ta="right">
                <Text size="sm" c="dimmed">
                  {adj.text}
                </Text>
              </Table.Td>
            </Table.Tr>
          );
        })}
      </Table.Tbody>
    </Table>
  );
}

function adjustmentKey(a: AnalysisAdjustment): string {
  return `${a.component_id}:${a.variable}`;
}

function AdjustmentsCard({ session, analysis, canEdit }: { session: TestSession; analysis: Analysis; canEdit: boolean }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const defaults = useMemo(
    () => new Set(analysis.adjustments.filter((a) => Math.abs(a.score) >= 1).map(adjustmentKey)),
    [analysis],
  );
  const [chosen, setChosen] = useState<Set<string>>(defaults);
  useEffect(() => setChosen(defaults), [defaults]);
  const [name, setName] = useState("");
  const [open, handlers] = useDisclosure(false);
  const create = useMutation({
    mutationFn: () =>
      api.correctedConfiguration(session.id, {
        name: name.trim(),
        adjustments: analysis.adjustments
          .filter((a) => chosen.has(adjustmentKey(a)))
          .map((a) => ({ component_id: a.component_id, variable: a.variable })),
      }),
    onSuccess: (c) => {
      void queryClient.invalidateQueries({ queryKey: ["rov", session.rov_id] });
      notifyOk(`Versión «${c.name}» creada en borrador.`);
      navigate(`/configurations/${c.id}`);
    },
    onError: (e) => notifyError(e),
  });
  const ms = analysis.mass_shift;
  return (
    <Card withBorder p="sm">
      <Group justify="space-between">
        <div>
          <Title order={5}>Correcciones más probables</Title>
          <Text size="xs" c="dimmed">
            Los cambios en los datos de los componentes que mejor explican el ensayo, según la
            incertidumbre de cada dato. Es una pista de qué revisar o medir, no una medición.
          </Text>
        </div>
        {canEdit && (
          <Button
            size="xs"
            variant="light"
            disabled={chosen.size === 0}
            onClick={() => {
              setName(`${session.configuration_name} · corregida`);
              handlers.open();
            }}
          >
            Crear versión corregida
          </Button>
        )}
      </Group>
      <Table verticalSpacing={3} className="num" mt="xs">
        <Table.Thead>
          <Table.Tr>
            {canEdit && <Table.Th w={30} />}
            <Table.Th>Componente</Table.Th>
            <Table.Th>Dato</Table.Th>
            <Table.Th ta="right">Modelo</Table.Th>
            <Table.Th ta="right">Corrección</Table.Th>
            <Table.Th ta="right">
              <Tooltip label="Lo improbable que es la corrección según la incertidumbre del dato" withArrow>
                <span>en σ</span>
              </Tooltip>
            </Table.Th>
            <Table.Th ta="right">
              <Tooltip label="Cuánto ha reducido el ensayo la incertidumbre de este dato" withArrow>
                <span>σ tras el ensayo</span>
              </Tooltip>
            </Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {analysis.adjustments.map((a) => {
            const k = adjustmentKey(a);
            const nominal = a.variable === "mass" || a.variable === "volume" ? adjustmentValue(a, a.nominal) : "—";
            return (
              <Table.Tr key={k}>
                {canEdit && (
                  <Table.Td>
                    <Checkbox
                      size="xs"
                      aria-label={`Aplicar ${a.component_name} ${VARIABLE_LABEL[a.variable]}`}
                      checked={chosen.has(k)}
                      onChange={(e) => {
                        const next = new Set(chosen);
                        if (e.currentTarget.checked) next.add(k);
                        else next.delete(k);
                        setChosen(next);
                      }}
                    />
                  </Table.Td>
                )}
                <Table.Td>
                  <Text size="sm">{a.component_name}</Text>
                </Table.Td>
                <Table.Td>
                  <Text size="sm">{VARIABLE_LABEL[a.variable]}</Text>
                </Table.Td>
                <Table.Td ta="right">{nominal}</Table.Td>
                <Table.Td ta="right" fw={600}>
                  {adjustmentValue(a, a.shift, true)}
                </Table.Td>
                <Table.Td ta="right">
                  <Badge size="sm" variant="light" tt="none" color={Math.abs(a.score) >= 2 ? "red" : Math.abs(a.score) >= 1 ? "orange" : "gray"}>
                    {fmt(Math.abs(a.score), 1)}σ
                  </Badge>
                </Table.Td>
                <Table.Td ta="right">
                  <Text size="xs" c="dimmed">
                    {fmt((100 * a.posterior_sigma) / a.prior_sigma, 0)} %
                  </Text>
                </Table.Td>
              </Table.Tr>
            );
          })}
        </Table.Tbody>
      </Table>
      {ms.x_m !== null && Math.abs(ms.total) >= 0.05 && (
        <Text size="xs" c="dimmed" mt={4}>
          En conjunto: {fmt(ms.total, 3, { sign: true })} kg de masa, centrada en x ≈ {fmt(ms.x_m * 1000, 0)} mm.
        </Text>
      )}
      <Modal opened={open} onClose={handlers.close} title="Crear versión corregida">
        <Stack>
          <Text size="sm">
            Se crea una configuración en borrador, copia de «{session.configuration_name}», con las{" "}
            {chosen.size} correcciones marcadas. Los datos corregidos pasan a «estimado» y llevan una
            nota. Después puedes usar el solver sobre ella y registrar el siguiente ensayo (P5).
          </Text>
          <TextInput label="Nombre" value={name} onChange={(e) => setName(e.currentTarget.value)} data-autofocus />
          <Group justify="flex-end">
            <Button disabled={!name.trim()} loading={create.isPending} onClick={() => create.mutate()}>
              Crear
            </Button>
          </Group>
        </Stack>
      </Modal>
    </Card>
  );
}

// --- fotos, vídeos y documentos ----------------------------------------------------------------

function AttachmentsCard(props: { session: TestSession; canEdit: boolean; onChanged: () => void }) {
  const { session, canEdit } = props;
  const [busy, setBusy] = useState(0);
  const upload = (files: FileList | null) => {
    if (!files?.length) return;
    const list = Array.from(files);
    setBusy(list.length);
    void Promise.all(
      list.map((f) =>
        api
          .uploadAttachment(session.id, f)
          .catch((e: unknown) => notifyError(e, `No se ha subido ${f.name}`))
          .finally(() => setBusy((n) => n - 1)),
      ),
    ).then(props.onChanged);
  };
  const remove = useMutation({
    mutationFn: (id: number) => api.deleteAttachment(id),
    onSuccess: props.onChanged,
    onError: (e) => notifyError(e),
  });
  const caption = useMutation({
    mutationFn: ({ id, text }: { id: number; text: string }) => api.updateAttachment(id, text),
    onSuccess: props.onChanged,
    onError: (e) => notifyError(e),
  });
  return (
    <Card withBorder p="sm">
      <Group justify="space-between">
        <Group gap={6}>
          <IconPaperclip size={16} />
          <Text size="sm" fw={600}>
            Fotos y adjuntos
          </Text>
        </Group>
        {canEdit && (
          <Button size="compact-xs" variant="light" component="label" leftSection={<IconUpload size={12} />} loading={busy > 0}>
            Subir
            <input
              type="file"
              multiple
              hidden
              accept="image/*,video/*,application/pdf,.xlsx,.csv,.txt,.log"
              onChange={(e) => {
                upload(e.currentTarget.files);
                e.currentTarget.value = "";
              }}
            />
          </Button>
        )}
      </Group>
      {session.attachments.length === 0 ? (
        <Text size="xs" c="dimmed" mt={4}>
          Fotos del montaje y de la actitud (P3), vídeos o registros de la IMU. Se guardan en la
          carpeta de datos y entran en las copias de seguridad.
        </Text>
      ) : (
        <Stack gap={6} mt="xs">
          {session.attachments.map((a) => (
            <Group key={a.id} gap="xs" wrap="nowrap" align="flex-start">
              {a.mime.startsWith("image/") ? (
                <Anchor href={api.attachmentUrl(a.id)} target="_blank">
                  <img src={api.attachmentUrl(a.id)} alt={a.filename} style={{ width: 72, height: 54, objectFit: "cover", borderRadius: 4 }} />
                </Anchor>
              ) : (
                <IconPaperclip size={20} />
              )}
              <div style={{ flex: 1, minWidth: 0 }}>
                <Anchor href={api.attachmentUrl(a.id)} target="_blank" size="sm" lineClamp={1}>
                  {a.filename}
                </Anchor>
                {canEdit ? (
                  <TextInput
                    size="xs"
                    variant="unstyled"
                    placeholder="Añade un pie de foto…"
                    defaultValue={a.caption}
                    onBlur={(e) => {
                      const text = e.currentTarget.value;
                      if (text !== a.caption) caption.mutate({ id: a.id, text });
                    }}
                  />
                ) : (
                  a.caption && <Text size="xs">{a.caption}</Text>
                )}
                <Text size="xs" c="dimmed">
                  {a.size_bytes >= 1024 * 1024 ? `${fmt(a.size_bytes / 1048576, 1)} MB` : `${fmt(a.size_bytes / 1024, 0)} KB`} · {a.uploaded_by}
                </Text>
              </div>
              {canEdit && (
                <ActionIcon
                  variant="subtle"
                  color="red"
                  aria-label={`Borrar ${a.filename}`}
                  onClick={() => window.confirm(`¿Borrar «${a.filename}» del ensayo?`) && remove.mutate(a.id)}
                >
                  <IconTrash size={14} />
                </ActionIcon>
              )}
            </Group>
          ))}
        </Stack>
      )}
    </Card>
  );
}
