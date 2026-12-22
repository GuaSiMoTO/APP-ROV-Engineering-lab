import {
  Alert,
  Anchor,
  Badge,
  Breadcrumbs,
  Button,
  Card,
  Checkbox,
  Group,
  Loader,
  Modal,
  Stack,
  Table,
  Text,
  TextInput,
  ThemeIcon,
  Timeline,
  Title,
  NumberInput,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import {
  IconArrowsDiff,
  IconFileText,
  IconFlask,
  IconLock,
  IconPencil,
  IconPlus,
  IconRobot,
  IconStack2,
  IconTimeline,
} from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { api, type TimelineEntry } from "../api/client";
import { StepModelsCard } from "../components/StepModelsCard";
import { ReportKindBadge } from "./ReportPage";
import { ValidationBadge } from "./TestSessionPage";
import { notifyError } from "../lib/notify";
import { useAuth } from "../lib/auth";

/** Profundidad de trabajo del ROV: la que se propone al calcular a profundidad. */
function WorkingDepth(props: { rovId: number; value: number | null; editable: boolean }) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<number | null>(props.value);
  const save = useMutation({
    mutationFn: (v: number | null) => api.updateRov(props.rovId, { working_depth_m: v }),
    onSuccess: (rov) => queryClient.setQueryData(["rov", props.rovId], rov),
    onError: (e) => notifyError(e),
  });
  if (!props.editable) {
    return props.value === null ? null : (
      <Text size="sm">
        <b>Profundidad de trabajo:</b> {props.value.toLocaleString("es-ES")} m
      </Text>
    );
  }
  return (
    <Group gap="xs" align="flex-end">
      <NumberInput
        size="xs"
        w={190}
        label="Profundidad de trabajo [m]"
        description="Para calcular con las espumas comprimidas"
        decimalSeparator=","
        min={0}
        max={11000}
        placeholder="sin indicar"
        value={draft ?? ""}
        onChange={(v) => setDraft(typeof v === "number" ? v : null)}
        onBlur={() => {
          if (draft !== props.value) save.mutate(draft);
        }}
      />
    </Group>
  );
}

const dateFmt = new Intl.DateTimeFormat("es-ES", { dateStyle: "short", timeStyle: "short" });

export function RovPage() {
  const rovId = Number(useParams().rovId);
  const { canEdit } = useAuth();
  const rov = useQuery({ queryKey: ["rov", rovId], queryFn: () => api.rov(rovId) });
  const [opened, { open, close }] = useDisclosure(false);
  const [selected, setSelected] = useState<number[]>([]);
  const navigate = useNavigate();

  if (rov.isLoading) return <Loader />;
  if (rov.error) return <Alert color="red">{rov.error.message}</Alert>;
  if (!rov.data) return null;
  const data = rov.data;
  const configs = data.configurations ?? [];
  const nameOf = new Map(configs.map((c) => [c.id, c.name]));

  return (
    <Stack maw={1100} mx="auto">
      <Breadcrumbs>
        <Anchor component={Link} to="/">
          ROV
        </Anchor>
        <Text>{data.code}</Text>
      </Breadcrumbs>
      <Group justify="space-between" align="flex-end">
        <div>
          <Title order={2}>
            {data.code} · {data.name}
          </Title>
          {data.rov_type && <Text c="dimmed">{data.rov_type}</Text>}
        </div>
        <Group gap="xs">
          <Button
            variant="default"
            leftSection={<IconArrowsDiff size={16} />}
            disabled={selected.length < 2}
            onClick={() => navigate(`/comparar?ids=${selected.join(",")}`)}
          >
            Comparar{selected.length > 0 ? ` (${selected.length})` : ""}
          </Button>
          {canEdit && (
            <Button leftSection={<IconPlus size={16} />} onClick={open}>
              Nueva configuración vacía
            </Button>
          )}
        </Group>
      </Group>
      {data.frame_origin_description && (
        <Text size="sm">
          <b>Origen de coordenadas:</b> {data.frame_origin_description}
        </Text>
      )}
      {data.notes && <Text size="sm">{data.notes}</Text>}
      <WorkingDepth rovId={data.id} value={data.working_depth_m ?? null} editable={canEdit} />

      <Card withBorder p={0}>
        <Table highlightOnHover verticalSpacing="sm">
          <Table.Thead>
            <Table.Tr>
              <Table.Th w={40} />
              <Table.Th>Configuración</Table.Th>
              <Table.Th w={120}>Estado</Table.Th>
              <Table.Th>Deriva de</Table.Th>
              <Table.Th>Componentes</Table.Th>
              <Table.Th w={150}>Modificada</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {configs.map((c) => (
              <Table.Tr key={c.id}>
                <Table.Td>
                  <Checkbox
                    aria-label={`Comparar ${c.name}`}
                    checked={selected.includes(c.id)}
                    disabled={!selected.includes(c.id) && selected.length >= 4}
                    onChange={(e) => {
                      const on = e.currentTarget.checked;
                      setSelected((s) => (on ? [...s, c.id] : s.filter((x) => x !== c.id)));
                    }}
                  />
                </Table.Td>
                <Table.Td>
                  <Anchor component={Link} to={`/configurations/${c.id}`} fw={600}>
                    {c.name}
                  </Anchor>
                  {c.notes && (
                    <Text size="xs" c="dimmed" lineClamp={1}>
                      {c.notes}
                    </Text>
                  )}
                </Table.Td>
                <Table.Td>
                  <StatusBadge status={c.status} />
                </Table.Td>
                <Table.Td>{c.parent_id ? (nameOf.get(c.parent_id) ?? `#${c.parent_id}`) : "—"}</Table.Td>
                <Table.Td>{c.component_count}</Table.Td>
                <Table.Td>{dateFmt.format(new Date(c.updated_at))}</Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Card>
      <StepModelsCard rovId={rovId} />
      <TestsCard rovId={rovId} />
      <ReportsCard rovId={rovId} />
      <TimelineCard rovId={rovId} />
      {configs.length > 1 && (
        <Text size="xs" c="dimmed">
          Marca de 2 a 4 configuraciones para compararlas; la primera que marques es la referencia.
        </Text>
      )}
      <NewConfigurationModal rovId={rovId} opened={opened} onClose={close} />
    </Stack>
  );
}

function ReportsCard({ rovId }: { rovId: number }) {
  const reports = useQuery({ queryKey: ["rov-reports", rovId], queryFn: () => api.rovReports(rovId) });
  if (!reports.data) return null;
  return (
    <Card withBorder p={0}>
      <div style={{ padding: "var(--mantine-spacing-sm)" }}>
        <Title order={5}>Informes</Title>
        <Text size="xs" c="dimmed">
          Se generan con el botón «Informe» de una configuración, de un ensayo o del comparador.
          Cada uno guarda sus datos y se puede imprimir o guardar en PDF.
        </Text>
      </div>
      {reports.data.length > 0 && (
        <Table highlightOnHover verticalSpacing="xs">
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Informe</Table.Th>
              <Table.Th>Tipo</Table.Th>
              <Table.Th>De</Table.Th>
              <Table.Th w={150}>Fecha</Table.Th>
              <Table.Th>Autor</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {reports.data.map((r) => (
              <Table.Tr key={r.id}>
                <Table.Td>
                  <Anchor component={Link} to={`/informes/${r.id}`} fw={600}>
                    {r.title}
                  </Anchor>
                </Table.Td>
                <Table.Td>
                  <ReportKindBadge kind={r.kind} />
                </Table.Td>
                <Table.Td>
                  <Text size="sm">{r.subject}</Text>
                </Table.Td>
                <Table.Td>{dateFmt.format(new Date(r.created_at))}</Table.Td>
                <Table.Td>{r.created_by}</Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
    </Card>
  );
}

const TIMELINE_ICON: Record<TimelineEntry["kind"], { icon: typeof IconPlus; color: string }> = {
  rov: { icon: IconRobot, color: "gray" },
  configuration: { icon: IconStack2, color: "blue" },
  freeze: { icon: IconLock, color: "dark" },
  edit: { icon: IconPencil, color: "gray" },
  test_session: { icon: IconFlask, color: "grape" },
  measurements: { icon: IconFlask, color: "grape" },
  report: { icon: IconFileText, color: "teal" },
  other: { icon: IconPencil, color: "gray" },
};

const SHOWN = 12;

function TimelineCard({ rovId }: { rovId: number }) {
  const timeline = useQuery({ queryKey: ["timeline", rovId], queryFn: () => api.timeline(rovId) });
  const [all, setAll] = useState(false);
  if (!timeline.data || timeline.data.length === 0) return null;
  const entries = all ? timeline.data : timeline.data.slice(0, SHOWN);
  return (
    <Card withBorder p="sm">
      <Group gap={6} mb="sm">
        <IconTimeline size={18} />
        <Title order={5}>Historial del ROV</Title>
      </Group>
      <Timeline bulletSize={22} lineWidth={2}>
        {entries.map((e, i) => {
          const { icon: Icon, color } = TIMELINE_ICON[e.kind];
          const when = dateFmt.format(new Date(e.at));
          const link = e.report_id
            ? `/informes/${e.report_id}`
            : e.test_session_id
              ? `/ensayos/${e.test_session_id}`
              : e.configuration_exists && e.configuration_id
                ? `/configurations/${e.configuration_id}`
                : null;
          return (
            <Timeline.Item
              key={`${e.at}-${i}`}
              bullet={
                <ThemeIcon size={22} radius="xl" color={color} variant="light">
                  <Icon size={13} />
                </ThemeIcon>
              }
              title={
                link ? (
                  <Anchor component={Link} to={link} size="sm" fw={500}>
                    {e.title}
                  </Anchor>
                ) : (
                  <Text size="sm" fw={500}>
                    {e.title}
                  </Text>
                )
              }
            >
              <Text size="xs" c="dimmed">
                {when}
                {e.user && ` · ${e.user}`}
              </Text>
            </Timeline.Item>
          );
        })}
      </Timeline>
      {timeline.data.length > SHOWN && (
        <Button size="compact-xs" variant="subtle" mt="xs" onClick={() => setAll(!all)}>
          {all ? "Ver menos" : `Ver todo (${timeline.data.length})`}
        </Button>
      )}
    </Card>
  );
}

function TestsCard({ rovId }: { rovId: number }) {
  const tests = useQuery({ queryKey: ["rov-tests", rovId], queryFn: () => api.rovTests(rovId) });
  if (!tests.data) return null;
  const { sessions, validated, validated_configurations: n } = tests.data;
  return (
    <Card withBorder p={0}>
      <Group justify="space-between" p="sm">
        <div>
          <Title order={5}>Ensayos</Title>
          <Text size="xs" c="dimmed">
            Para registrar uno, abre la configuración ensayada y pulsa «Registrar ensayo».
          </Text>
        </div>
        {sessions.length > 0 &&
          (validated ? (
            <Badge color="green">Modelo validado ({n} configuraciones)</Badge>
          ) : (
            <Badge color="gray" variant="light">
              Modelo sin validar ({n} de 2 configuraciones dentro de tolerancia)
            </Badge>
          ))}
      </Group>
      {sessions.length > 0 && (
        <Table highlightOnHover verticalSpacing="xs">
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Ensayo</Table.Th>
              <Table.Th>Fecha</Table.Th>
              <Table.Th>Configuración</Table.Th>
              <Table.Th>Mediciones</Table.Th>
              <Table.Th>Resultado</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {sessions.map((s) => (
              <Table.Tr key={s.id}>
                <Table.Td>
                  <Anchor component={Link} to={`/ensayos/${s.id}`} fw={600}>
                    {s.name}
                  </Anchor>
                  {s.operator && (
                    <Text size="xs" c="dimmed">
                      {s.operator}
                      {s.location && ` · ${s.location}`}
                    </Text>
                  )}
                </Table.Td>
                <Table.Td>{dateFmt.format(new Date(s.performed_at))}</Table.Td>
                <Table.Td>
                  <Anchor component={Link} to={`/configurations/${s.configuration_id}`}>
                    {s.configuration_name}
                  </Anchor>
                </Table.Td>
                <Table.Td>{s.measurement_count}</Table.Td>
                <Table.Td>
                  {s.within_tolerance === null ? (
                    <Text size="xs" c="dimmed">
                      faltan mediciones
                    </Text>
                  ) : (
                    <ValidationBadge within={s.within_tolerance} />
                  )}
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
    </Card>
  );
}

export function StatusBadge({ status }: { status: "draft" | "frozen" }) {
  return status === "frozen" ? (
    <Badge color="gray" variant="filled">
      Congelada
    </Badge>
  ) : (
    <Badge color="green" variant="light">
      Borrador
    </Badge>
  );
}

function NewConfigurationModal(props: { rovId: number; opened: boolean; onClose: () => void }) {
  const [name, setName] = useState("");
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const create = useMutation({
    mutationFn: () => api.createConfiguration(props.rovId, { name: name.trim() }),
    onSuccess: (config) => {
      void queryClient.invalidateQueries({ queryKey: ["rov", props.rovId] });
      void queryClient.invalidateQueries({ queryKey: ["rovs"] });
      props.onClose();
      navigate(`/configurations/${config.id}`);
    },
    onError: (e) => notifyError(e),
  });
  return (
    <Modal opened={props.opened} onClose={props.onClose} title="Nueva configuración">
      <Stack>
        <TextInput label="Nombre" value={name} onChange={(e) => setName(e.currentTarget.value)} />
        <Text size="xs" c="dimmed">
          Para partir de una existente, ábrela y usa «Crear versión a partir de esta».
        </Text>
        <Group justify="flex-end">
          <Button disabled={!name.trim()} loading={create.isPending} onClick={() => create.mutate()}>
            Crear
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
