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
  Title,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { IconArrowsDiff, IconPlus } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { api } from "../api/client";
import { ValidationBadge } from "./TestSessionPage";
import { notifyError } from "../lib/notify";
import { useAuth } from "../lib/auth";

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
      <TestsCard rovId={rovId} />
      {configs.length > 1 && (
        <Text size="xs" c="dimmed">
          Marca de 2 a 4 configuraciones para compararlas; la primera que marques es la referencia.
        </Text>
      )}
      <NewConfigurationModal rovId={rovId} opened={opened} onClose={close} />
    </Stack>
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
