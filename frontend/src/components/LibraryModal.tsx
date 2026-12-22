import {
  Alert,
  Badge,
  Button,
  Checkbox,
  Group,
  Modal,
  NumberInput,
  ScrollArea,
  Select,
  Stack,
  Table,
  Tabs,
  Text,
  TextInput,
} from "@mantine/core";
import { IconBooks, IconCopy, IconFlask2 } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";

import { api, type Component, type Vec3 } from "../api/client";
import { TYPE_LABEL } from "../lib/labels";
import { notifyError, notifyOk } from "../lib/notify";
import { fmt } from "../lib/units";
import { curveSummary } from "./CompressionModal";

/** Posición en mm (lo que se teclea) → m. */
function PositionInput(props: { value: Vec3; onChange: (v: Vec3) => void; label: string }) {
  return (
    <Group grow gap="xs" align="flex-end">
      {(["X", "Y", "Z"] as const).map((axis, i) => (
        <NumberInput
          key={axis}
          size="xs"
          label={i === 0 ? `${props.label} — ${axis} [mm]` : `${axis} [mm]`}
          decimalSeparator=","
          value={props.value[i]! * 1000}
          onChange={(v) => {
            const next = [...props.value] as Vec3;
            next[i] = (typeof v === "number" ? v : 0) / 1000;
            props.onChange(next);
          }}
        />
      ))}
    </Group>
  );
}

/** Añade componentes a un borrador desde el catálogo, un material u otra configuración. */
export function LibraryModal(props: {
  opened: boolean;
  onClose: () => void;
  configId: number;
  onAdded: (components: Component[]) => void;
}) {
  const [tab, setTab] = useState<string | null>("catalog");
  return (
    <Modal opened={props.opened} onClose={props.onClose} title="Añadir desde la biblioteca" size="xl">
      <Tabs value={tab} onChange={setTab} keepMounted={false}>
        <Tabs.List mb="sm">
          <Tabs.Tab value="catalog" leftSection={<IconBooks size={14} />}>
            Catálogo
          </Tabs.Tab>
          <Tabs.Tab value="material" leftSection={<IconFlask2 size={14} />}>
            Material y volumen
          </Tabs.Tab>
          <Tabs.Tab value="copy" leftSection={<IconCopy size={14} />}>
            De otra configuración
          </Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="catalog">
          <FromCatalog {...props} />
        </Tabs.Panel>
        <Tabs.Panel value="material">
          <FromMaterial {...props} />
        </Tabs.Panel>
        <Tabs.Panel value="copy">
          <FromConfiguration {...props} />
        </Tabs.Panel>
      </Tabs>
    </Modal>
  );
}

type Props = { configId: number; onAdded: (c: Component[]) => void; onClose: () => void };

function FromCatalog(props: Props) {
  const catalog = useQuery({ queryKey: ["catalog"], queryFn: api.catalog });
  const [selected, setSelected] = useState<number | null>(null);
  const [cg, setCg] = useState<Vec3>([0, 0, 0]);
  const [quantity, setQuantity] = useState(1);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const item = catalog.data?.find((x) => x.id === selected);
  useEffect(() => setName(item?.name ?? ""), [item]);
  if (catalog.data && catalog.data.length === 0) {
    return (
      <Alert color="blue">
        El catálogo está vacío. Para llenarlo, en la tabla de componentes de cualquier configuración
        pulsa el icono «Guardar en el catálogo» de la fila.
      </Alert>
    );
  }
  return (
    <Stack gap="xs">
      <ScrollArea h={260}>
        <Table highlightOnHover withTableBorder>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Componente</Table.Th>
              <Table.Th>Tipo</Table.Th>
              <Table.Th ta="right">Masa [kg]</Table.Th>
              <Table.Th ta="right">Volumen [L]</Table.Th>
              <Table.Th>Compresión</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {(catalog.data ?? []).map((x) => (
              <Table.Tr
                key={x.id}
                style={{ cursor: "pointer" }}
                bg={x.id === selected ? "var(--mantine-color-blue-light)" : undefined}
                onClick={() => setSelected(x.id)}
              >
                <Table.Td>
                  {x.name}
                  {x.group && (
                    <Text span size="xs" c="dimmed">
                      {" "}
                      · {x.group}
                    </Text>
                  )}
                  {x.has_shape && (
                    <Badge size="xs" variant="light" ml={6}>
                      forma
                    </Badge>
                  )}
                </Table.Td>
                <Table.Td>{TYPE_LABEL[x.displacement_type]}</Table.Td>
                <Table.Td ta="right">{fmt(x.mass_kg, 3)}</Table.Td>
                <Table.Td ta="right">{fmt(x.volume_m3 * 1000, 3)}</Table.Td>
                <Table.Td>
                  <Text size="xs">{curveSummary(x.compression)}</Text>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </ScrollArea>
      {item && (
        <>
          <Group grow>
            <TextInput size="xs" label="Nombre en esta configuración" value={name} onChange={(e) => setName(e.currentTarget.value)} />
            <NumberInput size="xs" label="Cantidad" min={1} value={quantity} onChange={(v) => setQuantity(typeof v === "number" ? Math.max(1, Math.round(v)) : 1)} />
          </Group>
          <PositionInput label="CG" value={cg} onChange={setCg} />
          <Text size="xs" c="dimmed">
            El CB se coloca con el mismo desplazamiento respecto al CG que en el catálogo. La
            posición queda como «estimada» hasta que se mida.
          </Text>
        </>
      )}
      <Group justify="flex-end">
        <Button
          disabled={!item || !name.trim()}
          loading={busy}
          onClick={() => {
            if (!item) return;
            setBusy(true);
            api
              .componentFromCatalog(props.configId, {
                catalog_item_id: item.id,
                cg_m: cg,
                quantity,
                name: name.trim(),
              })
              .then((c) => {
                notifyOk(`«${c.name}» añadido desde el catálogo.`);
                props.onAdded([c]);
                props.onClose();
              })
              .catch((e: unknown) => notifyError(e))
              .finally(() => setBusy(false));
          }}
        >
          Añadir
        </Button>
      </Group>
    </Stack>
  );
}

function FromMaterial(props: Props) {
  const materials = useQuery({ queryKey: ["materials"], queryFn: api.materials });
  const [materialId, setMaterialId] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [volumeL, setVolumeL] = useState<number | null>(null);
  const [cg, setCg] = useState<Vec3>([0, 0, 0]);
  const [busy, setBusy] = useState(false);
  const material = materials.data?.find((m) => String(m.id) === materialId);
  const mass = material && volumeL ? (material.density_kg_m3 * volumeL) / 1000 : null;
  return (
    <Stack gap="xs">
      <Group grow>
        <Select
          size="xs"
          label="Material"
          searchable
          data={(materials.data ?? []).map((m) => ({
            value: String(m.id),
            label: `${m.name} · ${fmt(m.density_kg_m3, 0)} kg/m³`,
          }))}
          value={materialId}
          onChange={setMaterialId}
        />
        <TextInput size="xs" label="Nombre" value={name} onChange={(e) => setName(e.currentTarget.value)} />
        <NumberInput
          size="xs"
          label="Volumen [L]"
          decimalSeparator=","
          min={0}
          value={volumeL ?? ""}
          onChange={(v) => setVolumeL(typeof v === "number" && v > 0 ? v : null)}
        />
      </Group>
      <PositionInput label="CG" value={cg} onChange={setCg} />
      {material && (
        <Text size="sm">
          {TYPE_LABEL[material.displacement_type]} · masa = {fmt(material.density_kg_m3, 0)} kg/m³ ×{" "}
          {volumeL ? fmt(volumeL, 3) : "…"} L = <b>{mass !== null ? `${fmt(mass, 3)} kg` : "…"}</b> ·{" "}
          compresión: {curveSummary(material.compression)}
        </Text>
      )}
      <Group justify="flex-end">
        <Button
          disabled={!material || !name.trim() || volumeL === null}
          loading={busy}
          onClick={() => {
            if (!material || volumeL === null) return;
            setBusy(true);
            api
              .componentFromMaterial(props.configId, {
                material_id: material.id,
                name: name.trim(),
                volume_m3: volumeL / 1000,
                volume_source: "cad",
                cg_m: cg,
                group: "",
                quantity: 1,
              })
              .then((c) => {
                notifyOk(`«${c.name}» añadido (${fmt(c.mass_kg, 3)} kg).`);
                props.onAdded([c]);
                props.onClose();
              })
              .catch((e: unknown) => notifyError(e))
              .finally(() => setBusy(false));
          }}
        >
          Añadir
        </Button>
      </Group>
    </Stack>
  );
}

function FromConfiguration(props: Props) {
  const rovs = useQuery({ queryKey: ["rovs"], queryFn: api.rovs });
  const [sourceId, setSourceId] = useState<string | null>(null);
  const [checked, setChecked] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const source = useQuery({
    queryKey: ["configuration", Number(sourceId)],
    queryFn: () => api.configuration(Number(sourceId)),
    enabled: sourceId !== null,
  });
  useEffect(() => setChecked(new Set()), [sourceId]);
  const options = useMemo(
    () =>
      (rovs.data ?? []).map((r) => ({
        group: `${r.code} · ${r.name}`,
        items: r.configurations
          .filter((c) => c.id !== props.configId)
          .map((c) => ({ value: String(c.id), label: `${r.code} · ${c.name}` })),
      })),
    [rovs.data, props.configId],
  );
  const components = source.data?.components ?? [];
  return (
    <Stack gap="xs">
      <Select
        size="xs"
        label="Configuración de origen (de este u otro ROV)"
        searchable
        data={options}
        value={sourceId}
        onChange={setSourceId}
      />
      {components.length > 0 && (
        <ScrollArea h={260}>
          <Table withTableBorder>
            <Table.Thead>
              <Table.Tr>
                <Table.Th w={30}>
                  <Checkbox
                    aria-label="Todos"
                    checked={checked.size === components.length}
                    indeterminate={checked.size > 0 && checked.size < components.length}
                    onChange={(e) =>
                      setChecked(e.currentTarget.checked ? new Set(components.map((c) => c.id)) : new Set())
                    }
                  />
                </Table.Th>
                <Table.Th>Componente</Table.Th>
                <Table.Th>Tipo</Table.Th>
                <Table.Th ta="right">Masa [kg]</Table.Th>
                <Table.Th ta="right">CG [mm]</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {components.map((c) => (
                <Table.Tr key={c.id}>
                  <Table.Td>
                    <Checkbox
                      aria-label={c.name}
                      checked={checked.has(c.id)}
                      onChange={(e) => {
                        const next = new Set(checked);
                        if (e.currentTarget.checked) next.add(c.id);
                        else next.delete(c.id);
                        setChecked(next);
                      }}
                    />
                  </Table.Td>
                  <Table.Td>{c.name}</Table.Td>
                  <Table.Td>{TYPE_LABEL[c.displacement_type]}</Table.Td>
                  <Table.Td ta="right">{fmt(c.mass_kg, 3)}</Table.Td>
                  <Table.Td ta="right">{c.cg_m.map((v) => fmt(v * 1000, 0)).join(" · ")}</Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </ScrollArea>
      )}
      <Text size="xs" c="dimmed">
        Se copian con todos sus datos (posición, fuentes, σ, curva y forma). Si el bastidor es
        distinto, revisa las posiciones.
      </Text>
      <Group justify="flex-end">
        <Button
          disabled={checked.size === 0 || sourceId === null}
          loading={busy}
          onClick={() => {
            setBusy(true);
            api
              .copyComponents(props.configId, Number(sourceId), [...checked])
              .then((cs) => {
                notifyOk(`${cs.length} componente(s) copiados.`);
                props.onAdded(cs);
                props.onClose();
              })
              .catch((e: unknown) => notifyError(e))
              .finally(() => setBusy(false));
          }}
        >
          Copiar {checked.size > 0 ? checked.size : ""}
        </Button>
      </Group>
    </Stack>
  );
}
