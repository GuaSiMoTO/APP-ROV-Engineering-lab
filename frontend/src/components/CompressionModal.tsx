import { ActionIcon, Alert, Button, Group, Modal, NumberInput, Select, Stack, Table, Text } from "@mantine/core";
import { IconPlus, IconTrash } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { api, type CompressionCurve } from "../api/client";
import { fmt } from "../lib/units";

type Point = { depth: number | null; percent: number | null };

/** «2 puntos · −2,5 % a 3000 m» o «sin curva». */
export function curveSummary(curve: CompressionCurve | null | undefined): string {
  if (!curve || curve.length === 0) return "sin curva";
  const last = curve[curve.length - 1]!;
  const change = (last[1] - 1) * 100;
  return `${curve.length} punto${curve.length === 1 ? "" : "s"} · ${fmt(change, 1, { sign: true })} % a ${fmt(last[0], 0)} m`;
}

function check(points: Point[]): string | null {
  let previous = -1;
  for (const p of points) {
    if (p.depth === null || p.percent === null) return "Completa todas las filas o bórralas.";
    if (p.depth < 0 || p.depth > 11000) return "Las profundidades van de 0 a 11 000 m.";
    if (p.depth <= previous) return "Las profundidades deben ir de menor a mayor, sin repetir.";
    if (p.percent < 50 || p.percent > 110) return "El volumen debe estar entre el 50 % y el 110 %.";
    previous = p.depth;
  }
  return null;
}

/** Edita la curva de compresión: volumen a cada profundidad respecto al de superficie. */
export function CompressionModal(props: {
  opened: boolean;
  onClose: () => void;
  title: string;
  curve: CompressionCurve | null | undefined;
  readOnly?: boolean;
  onSave: (curve: CompressionCurve | null) => Promise<unknown>;
}) {
  const [points, setPoints] = useState<Point[]>([]);
  const [busy, setBusy] = useState(false);
  const materials = useQuery({ queryKey: ["materials"], queryFn: api.materials, enabled: props.opened });
  useEffect(() => {
    if (props.opened) {
      setPoints((props.curve ?? []).map(([d, r]) => ({ depth: d, percent: r * 100 })));
    }
  }, [props.opened, props.curve]);
  const error = check(points);
  const withCurve = (materials.data ?? []).filter((m) => m.compression && m.compression.length > 0);
  const set = (i: number, patch: Partial<Point>) =>
    setPoints((ps) => ps.map((p, j) => (j === i ? { ...p, ...patch } : p)));
  return (
    <Modal opened={props.opened} onClose={props.onClose} title={props.title} size="md">
      <Stack gap="xs">
        <Text size="sm" c="dimmed">
          Volumen a cada profundidad, en % del volumen en superficie (lo da el fabricante de la
          espuma). Se supone 100 % a 0 m y se interpola entre puntos; más allá del último se
          extrapola y se avisa.
        </Text>
        {!props.readOnly && withCurve.length > 0 && (
          <Select
            size="xs"
            placeholder="Copiar la curva de un material…"
            data={withCurve.map((m) => ({ value: String(m.id), label: m.name }))}
            value={null}
            onChange={(v) => {
              const m = withCurve.find((x) => String(x.id) === v);
              if (m?.compression) setPoints(m.compression.map(([d, r]) => ({ depth: d, percent: r * 100 })));
            }}
          />
        )}
        <Table withTableBorder>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Profundidad [m]</Table.Th>
              <Table.Th>Volumen [%]</Table.Th>
              <Table.Th w={40} />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {points.map((p, i) => (
              <Table.Tr key={i}>
                <Table.Td>
                  <NumberInput
                    size="xs"
                    decimalSeparator=","
                    readOnly={props.readOnly}
                    value={p.depth ?? ""}
                    onChange={(v) => set(i, { depth: typeof v === "number" ? v : null })}
                  />
                </Table.Td>
                <Table.Td>
                  <NumberInput
                    size="xs"
                    decimalSeparator=","
                    decimalScale={3}
                    readOnly={props.readOnly}
                    value={p.percent ?? ""}
                    onChange={(v) => set(i, { percent: typeof v === "number" ? v : null })}
                  />
                </Table.Td>
                <Table.Td>
                  {!props.readOnly && (
                    <ActionIcon
                      variant="subtle"
                      color="red"
                      aria-label="Quitar punto"
                      onClick={() => setPoints((ps) => ps.filter((_, j) => j !== i))}
                    >
                      <IconTrash size={14} />
                    </ActionIcon>
                  )}
                </Table.Td>
              </Table.Tr>
            ))}
            {points.length === 0 && (
              <Table.Tr>
                <Table.Td colSpan={3}>
                  <Text size="sm" c="dimmed">
                    Sin curva: el volumen no cambia con la profundidad.
                  </Text>
                </Table.Td>
              </Table.Tr>
            )}
          </Table.Tbody>
        </Table>
        {!props.readOnly && (
          <>
            <Group justify="space-between">
              <Button
                size="xs"
                variant="light"
                leftSection={<IconPlus size={14} />}
                disabled={points.length >= 50}
                onClick={() => {
                  const last = points[points.length - 1];
                  setPoints([...points, { depth: (last?.depth ?? 0) + 1000, percent: last?.percent ?? 100 }]);
                }}
              >
                Añadir punto
              </Button>
              {points.length > 0 && (
                <Button size="xs" variant="subtle" color="red" onClick={() => setPoints([])}>
                  Quitar la curva
                </Button>
              )}
            </Group>
            {error && points.length > 0 && <Alert color="orange" p="xs">{error}</Alert>}
            <Group justify="flex-end">
              <Button
                disabled={error !== null && points.length > 0}
                loading={busy}
                onClick={() => {
                  setBusy(true);
                  const curve: CompressionCurve | null = points.length
                    ? points.map((p) => [p.depth!, p.percent! / 100])
                    : null;
                  props
                    .onSave(curve)
                    .then(() => props.onClose())
                    .catch(() => undefined)
                    .finally(() => setBusy(false));
                }}
              >
                Guardar
              </Button>
            </Group>
          </>
        )}
      </Stack>
    </Modal>
  );
}
