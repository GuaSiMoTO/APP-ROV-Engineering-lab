import {
  ActionIcon,
  Badge,
  Button,
  Card,
  Group,
  Modal,
  NumberInput,
  Select,
  Stack,
  Table,
  Tabs,
  Text,
  Textarea,
  TextInput,
  Title,
  Tooltip,
} from "@mantine/core";
import { IconEdit, IconPlus, IconTrash } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import {
  api,
  type CatalogItem,
  type CatalogItemIn,
  type CompressionCurve,
  type DisplacementType,
  type Material,
  type MaterialIn,
  type Source,
} from "../api/client";
import { CompressionModal, curveSummary } from "../components/CompressionModal";
import { useAuth } from "../lib/auth";
import { SOURCE_LABEL, SOURCE_ORDER, TYPE_LABEL, TYPE_ORDER } from "../lib/labels";
import { notifyError, notifyOk } from "../lib/notify";
import { fmt } from "../lib/units";

/** Materiales y catálogo de componentes, comunes a todos los ROV. */
export function LibraryPage() {
  return (
    <Stack gap="sm">
      <div>
        <Title order={3}>Biblioteca</Title>
        <Text size="sm" c="dimmed">
          Común a todos los ROV. Los componentes se añaden a un borrador con «Añadir desde la
          biblioteca»; para guardar uno en el catálogo, usa el icono de su fila en la tabla de
          componentes.
        </Text>
      </div>
      <Tabs defaultValue="materials" keepMounted={false}>
        <Tabs.List mb="sm">
          <Tabs.Tab value="materials">Materiales</Tabs.Tab>
          <Tabs.Tab value="catalog">Catálogo de componentes</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="materials">
          <MaterialsTab />
        </Tabs.Panel>
        <Tabs.Panel value="catalog">
          <CatalogTab />
        </Tabs.Panel>
      </Tabs>
    </Stack>
  );
}

const EMPTY_MATERIAL: MaterialIn = {
  name: "",
  density_kg_m3: 1000,
  displacement_type: "solid",
  density_source: "estimated",
  compression: null,
  notes: "",
};

function MaterialsTab() {
  const { canEdit } = useAuth();
  const queryClient = useQueryClient();
  const materials = useQuery({ queryKey: ["materials"], queryFn: api.materials });
  const [editing, setEditing] = useState<Material | "new" | null>(null);
  const remove = useMutation({
    mutationFn: (m: Material) => api.deleteMaterial(m.id),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["materials"] }),
    onError: (e) => notifyError(e),
  });
  return (
    <Card withBorder p="sm">
      <Group justify="space-between" mb="xs">
        <Text size="sm" c="dimmed">
          Densidades para crear componentes a partir de su volumen. Los valores iniciales son de
          tablas: cámbialos por los del taller.
        </Text>
        {canEdit && (
          <Button size="xs" leftSection={<IconPlus size={14} />} onClick={() => setEditing("new")}>
            Nuevo material
          </Button>
        )}
      </Group>
      <Table striped withTableBorder>
        <Table.Thead>
          <Table.Tr>
            <Table.Th>Material</Table.Th>
            <Table.Th ta="right">Densidad [kg/m³]</Table.Th>
            <Table.Th>Tipo</Table.Th>
            <Table.Th>Fuente</Table.Th>
            <Table.Th>Compresión</Table.Th>
            <Table.Th>Notas</Table.Th>
            <Table.Th w={70} />
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {(materials.data ?? []).map((m) => (
            <Table.Tr key={m.id}>
              <Table.Td>{m.name}</Table.Td>
              <Table.Td ta="right">{fmt(m.density_kg_m3, 1)}</Table.Td>
              <Table.Td>{TYPE_LABEL[m.displacement_type ?? "solid"]}</Table.Td>
              <Table.Td>{SOURCE_LABEL[m.density_source ?? "estimated"]}</Table.Td>
              <Table.Td>
                <Text size="xs">{curveSummary(m.compression)}</Text>
              </Table.Td>
              <Table.Td>
                <Text size="xs" c="dimmed">
                  {m.notes}
                </Text>
              </Table.Td>
              <Table.Td>
                {canEdit && (
                  <Group gap={2} wrap="nowrap">
                    <ActionIcon variant="subtle" aria-label="Editar" onClick={() => setEditing(m)}>
                      <IconEdit size={15} />
                    </ActionIcon>
                    <ActionIcon
                      variant="subtle"
                      color="red"
                      aria-label="Borrar"
                      onClick={() => window.confirm(`¿Borrar el material «${m.name}»?`) && remove.mutate(m)}
                    >
                      <IconTrash size={15} />
                    </ActionIcon>
                  </Group>
                )}
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
      <MaterialModal material={editing} onClose={() => setEditing(null)} />
    </Card>
  );
}

function MaterialModal(props: { material: Material | "new" | null; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [form, setForm] = useState<MaterialIn>(EMPTY_MATERIAL);
  const [curveOpen, setCurveOpen] = useState(false);
  useEffect(() => {
    if (props.material === "new") setForm(EMPTY_MATERIAL);
    else if (props.material) setForm({ ...props.material });
  }, [props.material]);
  const save = useMutation({
    mutationFn: () =>
      props.material === "new" || props.material === null
        ? api.createMaterial(form)
        : api.updateMaterial(props.material.id, form),
    onSuccess: (m) => {
      void queryClient.invalidateQueries({ queryKey: ["materials"] });
      notifyOk(`Material «${m.name}» guardado.`);
      props.onClose();
    },
    onError: (e) => notifyError(e),
  });
  return (
    <Modal
      opened={props.material !== null}
      onClose={props.onClose}
      title={props.material === "new" ? "Nuevo material" : "Editar material"}
    >
      <Stack gap="xs">
        <TextInput label="Nombre" value={form.name} onChange={(e) => setForm({ ...form, name: e.currentTarget.value })} />
        <Group grow>
          <NumberInput
            label="Densidad [kg/m³]"
            decimalSeparator=","
            min={1}
            value={form.density_kg_m3}
            onChange={(v) => typeof v === "number" && setForm({ ...form, density_kg_m3: v })}
          />
          <Select
            label="Fuente"
            data={SOURCE_ORDER.map((s) => ({ value: s, label: SOURCE_LABEL[s] }))}
            value={form.density_source ?? "estimated"}
            onChange={(v) => v && setForm({ ...form, density_source: v as Source })}
          />
        </Group>
        <Select
          label="Tipo de los componentes que se creen"
          data={TYPE_ORDER.map((t) => ({ value: t, label: TYPE_LABEL[t] }))}
          value={form.displacement_type ?? "solid"}
          onChange={(v) => v && setForm({ ...form, displacement_type: v as DisplacementType })}
        />
        <Group justify="space-between">
          <Text size="sm">Compresión: {curveSummary(form.compression)}</Text>
          <Button size="xs" variant="light" onClick={() => setCurveOpen(true)}>
            Editar curva
          </Button>
        </Group>
        <Textarea label="Notas" autosize value={form.notes ?? ""} onChange={(e) => setForm({ ...form, notes: e.currentTarget.value })} />
        <Group justify="flex-end">
          <Button disabled={!form.name.trim()} loading={save.isPending} onClick={() => save.mutate()}>
            Guardar
          </Button>
        </Group>
      </Stack>
      <CompressionModal
        opened={curveOpen}
        onClose={() => setCurveOpen(false)}
        title={`Curva de compresión · ${form.name || "material"}`}
        curve={form.compression as CompressionCurve | null}
        onSave={async (curve) => setForm((f) => ({ ...f, compression: curve }))}
      />
    </Modal>
  );
}

function toIn(x: CatalogItem): CatalogItemIn {
  const { id: _id, has_shape: _s, created_by: _b, created_at: _c, updated_at: _u, ...rest } = x;
  return rest;
}

function CatalogTab() {
  const { canEdit } = useAuth();
  const queryClient = useQueryClient();
  const catalog = useQuery({ queryKey: ["catalog"], queryFn: api.catalog });
  const [editing, setEditing] = useState<CatalogItem | null>(null);
  const remove = useMutation({
    mutationFn: (x: CatalogItem) => api.deleteCatalogItem(x.id),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["catalog"] }),
    onError: (e) => notifyError(e),
  });
  return (
    <Card withBorder p="sm">
      {catalog.data?.length === 0 && (
        <Text size="sm" c="dimmed">
          Aún no hay componentes. En la tabla de componentes de una configuración, pulsa el icono
          «Guardar en el catálogo» de la fila (un motor, una batería, una carcasa…).
        </Text>
      )}
      {(catalog.data?.length ?? 0) > 0 && (
        <Table striped withTableBorder>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Componente</Table.Th>
              <Table.Th>Grupo</Table.Th>
              <Table.Th>Tipo</Table.Th>
              <Table.Th ta="right">Masa [kg]</Table.Th>
              <Table.Th ta="right">Volumen [L]</Table.Th>
              <Table.Th>Fuentes</Table.Th>
              <Table.Th>Compresión</Table.Th>
              <Table.Th>Añadido por</Table.Th>
              <Table.Th w={70} />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {(catalog.data ?? []).map((x) => (
              <Table.Tr key={x.id}>
                <Table.Td>
                  {x.name}
                  {x.has_shape && (
                    <Tooltip label="Tiene forma para la flotación en superficie">
                      <Badge size="xs" variant="light" ml={6}>
                        forma
                      </Badge>
                    </Tooltip>
                  )}
                </Table.Td>
                <Table.Td>{x.group}</Table.Td>
                <Table.Td>{TYPE_LABEL[x.displacement_type]}</Table.Td>
                <Table.Td ta="right">{fmt(x.mass_kg, 3)}</Table.Td>
                <Table.Td ta="right">{fmt(x.volume_m3 * 1000, 3)}</Table.Td>
                <Table.Td>
                  <Text size="xs">
                    {SOURCE_LABEL[x.mass_source]} / {SOURCE_LABEL[x.volume_source]}
                  </Text>
                </Table.Td>
                <Table.Td>
                  <Text size="xs">{curveSummary(x.compression)}</Text>
                </Table.Td>
                <Table.Td>
                  <Text size="xs" c="dimmed">
                    {x.created_by} · {new Date(x.created_at).toLocaleDateString("es-ES")}
                  </Text>
                </Table.Td>
                <Table.Td>
                  {canEdit && (
                    <Group gap={2} wrap="nowrap">
                      <ActionIcon variant="subtle" aria-label="Editar" onClick={() => setEditing(x)}>
                        <IconEdit size={15} />
                      </ActionIcon>
                      <ActionIcon
                        variant="subtle"
                        color="red"
                        aria-label="Borrar"
                        onClick={() => window.confirm(`¿Quitar «${x.name}» del catálogo?`) && remove.mutate(x)}
                      >
                        <IconTrash size={15} />
                      </ActionIcon>
                    </Group>
                  )}
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
      <CatalogModal item={editing} onClose={() => setEditing(null)} />
    </Card>
  );
}

function CatalogModal(props: { item: CatalogItem | null; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [form, setForm] = useState<CatalogItemIn | null>(null);
  const [curveOpen, setCurveOpen] = useState(false);
  useEffect(() => setForm(props.item ? toIn(props.item) : null), [props.item]);
  const save = useMutation({
    mutationFn: () => api.updateCatalogItem(props.item!.id, form!),
    onSuccess: (x) => {
      void queryClient.invalidateQueries({ queryKey: ["catalog"] });
      notifyOk(`«${x.name}» guardado en el catálogo.`);
      props.onClose();
    },
    onError: (e) => notifyError(e),
  });
  return (
    <Modal opened={props.item !== null} onClose={props.onClose} title="Editar componente del catálogo">
      {form && (
        <Stack gap="xs">
          <Group grow>
            <TextInput label="Nombre" value={form.name} onChange={(e) => setForm({ ...form, name: e.currentTarget.value })} />
            <TextInput label="Grupo" value={form.group ?? ""} onChange={(e) => setForm({ ...form, group: e.currentTarget.value })} />
          </Group>
          <Group grow>
            <NumberInput
              label="Masa [kg]"
              decimalSeparator=","
              min={0}
              value={form.mass_kg}
              onChange={(v) => typeof v === "number" && setForm({ ...form, mass_kg: v })}
            />
            <NumberInput
              label="Volumen [L]"
              decimalSeparator=","
              min={0}
              value={form.volume_m3 * 1000}
              onChange={(v) => typeof v === "number" && setForm({ ...form, volume_m3: v / 1000 })}
            />
          </Group>
          <Group justify="space-between">
            <Text size="sm">Compresión: {curveSummary(form.compression)}</Text>
            <Button size="xs" variant="light" onClick={() => setCurveOpen(true)}>
              Editar curva
            </Button>
          </Group>
          <Textarea label="Notas" autosize value={form.notes ?? ""} onChange={(e) => setForm({ ...form, notes: e.currentTarget.value })} />
          <Text size="xs" c="dimmed">
            Los cambios valen para lo que se añada a partir de ahora: los ROV que ya lo tienen
            conservan su copia.
          </Text>
          <Group justify="flex-end">
            <Button disabled={!form.name.trim()} loading={save.isPending} onClick={() => save.mutate()}>
              Guardar
            </Button>
          </Group>
          <CompressionModal
            opened={curveOpen}
            onClose={() => setCurveOpen(false)}
            title={`Curva de compresión · ${form.name}`}
            curve={form.compression as CompressionCurve | null}
            onSave={async (curve) => setForm((f) => (f ? { ...f, compression: curve } : f))}
          />
        </Stack>
      )}
    </Modal>
  );
}
