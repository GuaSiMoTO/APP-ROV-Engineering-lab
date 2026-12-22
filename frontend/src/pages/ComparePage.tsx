// Comparador de configuraciones (escenarios A/B/C/D): cifras clave con su diferencia
// respecto a A y tabla de componentes con lo que cambia en cada una.
import {
  Alert,
  Anchor,
  Badge,
  Breadcrumbs,
  Button,
  Card,
  Group,
  Loader,
  Stack,
  Switch,
  Table,
  Text,
  Title,
  Tooltip,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { IconFileText } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";

import {
  api,
  type Comparison,
  type Component,
  type ComponentDiff,
  type ResultSummary,
  waterBody,
} from "../api/client";
import { ReportModal } from "../components/ReportModal";
import { useAuth } from "../lib/auth";
import { WaterBar } from "../components/WaterBar";
import { fmt, fmtQ } from "../lib/units";
import { useDepth, useWater, waterName } from "../lib/water";

const LETTERS = ["A", "B", "C", "D"];

const STATUS: Record<ComponentDiff["status"], { label: string; color: string }> = {
  same: { label: "igual", color: "gray" },
  changed: { label: "cambia", color: "orange" },
  added: { label: "nuevo", color: "green" },
  removed: { label: "falta", color: "red" },
};

const FIELD_LABEL: Record<string, string> = {
  installed: "instalado",
  quantity: "cantidad",
  mass_kg: "masa",
  volume_m3: "volumen",
  displacement_type: "tipo",
  cg_m: "CG",
  cb_m: "CB",
  group: "grupo",
  compression: "compresión",
};

/** Filas de cifras clave: cómo sacar el valor, decimales, unidad y si «más» es mejor. */
const METRICS: {
  label: string;
  unit: string;
  decimals: number;
  value: (r: ResultSummary) => number | null;
  hint?: string;
  /** Con signo (+/−) las magnitudes con sentido: flotabilidad, ángulos, coordenadas. */
  signed?: boolean;
}[] = [
  { label: "Flotabilidad neta", unit: "kg", decimals: 3, value: (r) => r.net_buoyancy_kg, signed: true },
  {
    label: "Cabeceo",
    unit: "°",
    decimals: 1,
    value: (r) => r.attitude?.bow_up_deg ?? null,
    hint: "+ proa arriba (la popa cae)",
    signed: true,
  },
  {
    label: "Escora",
    unit: "°",
    decimals: 1,
    value: (r) => r.attitude?.heel_starboard_deg ?? null,
    hint: "+ hacia estribor",
    signed: true,
  },
  { label: "Masa total", unit: "kg", decimals: 3, value: (r) => r.total_mass_kg },
  { label: "Volumen", unit: "L", decimals: 3, value: (r) => r.displaced_volume_m3 * 1000 },
  { label: "CG x", unit: "mm", decimals: 1, value: (r) => r.cg_m[0] * 1000, signed: true },
  { label: "CG y", unit: "mm", decimals: 1, value: (r) => r.cg_m[1] * 1000, signed: true },
  { label: "CG z", unit: "mm", decimals: 1, value: (r) => r.cg_m[2] * 1000, signed: true },
  {
    label: "BG vertical",
    unit: "mm",
    decimals: 1,
    value: (r) => (r.effective_offset_m ? r.effective_offset_m[2] * 1000 : null),
    hint: "Distancia vertical del CG al punto de empuje (con cargas): más = más estable",
  },
  {
    label: "Rigidez K",
    unit: "N·m/rad",
    decimals: 2,
    value: (r) => r.righting_stiffness_nm_per_rad,
  },
];

export function parseIds(text: string | null): number[] {
  return (text ?? "")
    .split(",")
    .map((x) => Number(x))
    .filter((x) => Number.isInteger(x) && x > 0);
}

export function ComparePage() {
  const [params] = useSearchParams();
  const ids = parseIds(params.get("ids"));
  const [water, setWater] = useWater();
  const [depth, setDepth] = useDepth();
  const { canEdit } = useAuth();
  const [reportOpen, reportHandlers] = useDisclosure(false);
  const environments = useQuery({ queryKey: ["environments"], queryFn: api.environments });
  const comparison = useQuery({
    queryKey: ["compare", ids, water, depth],
    queryFn: () => api.compare(ids, water!, depth),
    enabled: water !== null && ids.length >= 2,
    retry: false,
  });

  const configs = comparison.data?.configurations ?? [];
  const rovId = configs[0]?.rov_id;

  return (
    <Stack gap="sm" maw={1400} mx="auto">
      <Breadcrumbs>
        <Anchor component={Link} to="/">
          ROV
        </Anchor>
        {rovId && (
          <Anchor component={Link} to={`/rovs/${rovId}`}>
            {configs[0]?.rov_code}
          </Anchor>
        )}
        <Text>Comparar</Text>
      </Breadcrumbs>
      <Group justify="space-between">
        <Title order={3}>Comparar configuraciones</Title>
        {canEdit && comparison.data && (
          <Button size="xs" variant="default" leftSection={<IconFileText size={14} />} onClick={reportHandlers.open}>
            Informe
          </Button>
        )}
      </Group>
      <WaterBar
        environments={environments.data ?? []}
        water={water}
        onWater={setWater}
        depth={depth}
        onDepth={setDepth}
      />

      {ids.length < 2 && (
        <Alert color="blue">
          Elige de 2 a 4 configuraciones en la página del ROV para compararlas.
        </Alert>
      )}
      {water === null && <Alert color="orange">Elige el agua para calcular.</Alert>}
      {comparison.isLoading && <Loader />}
      {comparison.error && <Alert color="red">{comparison.error.message}</Alert>}

      {comparison.data && <ComparisonView data={comparison.data} />}
      {comparison.data && water !== null && (
        <ReportModal
          opened={reportOpen}
          onClose={reportHandlers.close}
          defaultTitle={`Comparación: ${configs.map((c) => c.name).join(" frente a ")}`}
          description={`Comparación de ${configs.length} configuraciones con ${waterName(water, environments.data ?? [])}, con «${configs[0]?.name}» como referencia.`}
          willFreeze={configs.filter((c) => c.status === "draft").map((c) => c.name)}
          onCreate={(title, notes) =>
            api.comparisonReport({ title, notes, configuration_ids: ids, ...waterBody(water) })
          }
        />
      )}
    </Stack>
  );
}

/** Cifras clave y componentes de una comparación (página Comparar e informe). */
export function ComparisonView({ data, links = true }: { data: Comparison; links?: boolean }) {
  const [onlyDiffs, setOnlyDiffs] = useState(true);
  const configs = data.configurations;
  const rovId = configs[0]?.rov_id;
  const rows = data.components.filter((d) => !onlyDiffs || d.status !== "same");
  return (
    <>
      <Card withBorder p={0}>
        <Table verticalSpacing={6} className="num">
          <Table.Thead>
            <Table.Tr>
              <Table.Th />
              {configs.map((c, i) => (
                <Table.Th key={c.id} ta="right">
                  {links ? (
                    <Anchor component={Link} to={`/configurations/${c.id}`} fw={700}>
                      {LETTERS[i]} · {c.name}
                    </Anchor>
                  ) : (
                    <Text fw={700} size="sm">
                      {LETTERS[i]} · {c.name}
                    </Text>
                  )}
                  {c.rov_id !== rovId && (
                    <Text size="xs" c="dimmed">
                      {c.rov_code}
                    </Text>
                  )}
                </Table.Th>
              ))}
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {METRICS.map((m) => {
              const base = configs[0]?.result ? m.value(configs[0].result) : null;
              return (
                <Table.Tr key={m.label}>
                  <Table.Td>
                    <Tooltip label={m.hint} disabled={!m.hint}>
                      <Text size="sm" c="dimmed">
                        {m.label} [{m.unit}]
                      </Text>
                    </Tooltip>
                  </Table.Td>
                  {configs.map((c, i) => {
                    if (!c.result) {
                      return (
                        <Table.Td key={c.id} ta="right">
                          <Text size="xs" c="red">
                            {c.error ?? "—"}
                          </Text>
                        </Table.Td>
                      );
                    }
                    const v = m.value(c.result);
                    const delta = i > 0 && v !== null && base !== null ? v - base : null;
                    const shown = delta !== null && Math.abs(delta) >= 0.5 * 10 ** -m.decimals;
                    return (
                      <Table.Td key={c.id} ta="right">
                        <Text size="sm" fw={500} span>
                          {fmt(v, m.decimals, { sign: m.signed ?? false })}
                        </Text>
                        {shown && (
                          <Text size="xs" c="dimmed" span ml={6}>
                            ({fmt(delta, m.decimals, { sign: true })})
                          </Text>
                        )}
                      </Table.Td>
                    );
                  })}
                </Table.Tr>
              );
            })}
          </Table.Tbody>
        </Table>
        <Text size="xs" c="dimmed" px="sm" py={4}>
          Entre paréntesis, la diferencia con A. {data.environment.name}.
        </Text>
      </Card>

      <Card withBorder p={0}>
        <Group justify="space-between" p="sm">
          <Title order={5}>Componentes</Title>
          <Switch
            className="no-print"
            size="xs"
            label="Solo los que cambian"
            checked={onlyDiffs}
            onChange={(e) => setOnlyDiffs(e.currentTarget.checked)}
          />
        </Group>
        <Table verticalSpacing={4} className="num" striped>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Componente</Table.Th>
              <Table.Th>Cambio</Table.Th>
              {configs.map((c, i) => (
                <Table.Th key={c.id}>
                  {LETTERS[i]}{" "}
                  <Text span size="xs" c="dimmed" fw={400}>
                    masa · volumen · CG (x, y, z)
                  </Text>
                </Table.Th>
              ))}
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {rows.map((d) => (
              <Table.Tr key={d.key}>
                <Table.Td>
                  <Text size="sm">{d.key}</Text>
                </Table.Td>
                <Table.Td>
                  <Badge size="sm" variant="light" color={STATUS[d.status].color}>
                    {STATUS[d.status].label}
                  </Badge>
                  {d.changed_fields.length > 0 && (
                    <Text size="xs" c="dimmed">
                      {d.changed_fields
                        .filter((f) => !(f === "cb_m" && d.changed_fields.includes("cg_m")))
                        .map((f) => FIELD_LABEL[f] ?? f)
                        .join(", ")}
                    </Text>
                  )}
                </Table.Td>
                {d.components.map((c, i) => (
                  <Table.Td key={configs[i]?.id ?? i}>
                    <ComponentCell component={c} changed={i > 0 ? d.changed_fields : []} />
                  </Table.Td>
                ))}
              </Table.Tr>
            ))}
            {rows.length === 0 && (
              <Table.Tr>
                <Table.Td colSpan={2 + configs.length}>
                  <Text size="sm" c="dimmed">
                    Los componentes son iguales en todas.
                  </Text>
                </Table.Td>
              </Table.Tr>
            )}
          </Table.Tbody>
        </Table>
      </Card>
    </>
  );
}

function ComponentCell({ component: c, changed }: { component: Component | null; changed: string[] }) {
  if (!c) {
    return (
      <Text size="xs" c="dimmed">
        —
      </Text>
    );
  }
  const hl = (field: string) => (changed.includes(field) ? 700 : 400);
  const qty = c.quantity > 1 ? `${c.quantity} × ` : "";
  return (
    <Text size="xs" c={c.installed ? undefined : "dimmed"} td={c.installed ? undefined : "line-through"}>
      <Text span fw={Math.max(hl("mass_kg"), hl("quantity"))} size="xs">
        {qty}
        {fmtQ(c.mass_kg, "mass", 3)} kg
      </Text>
      {" · "}
      <Text span fw={hl("volume_m3")} size="xs">
        {fmtQ(c.volume_m3, "volume", 3)} L
      </Text>
      {" · "}
      <Text span fw={hl("cg_m")} size="xs">
        ({c.cg_m.map((v) => fmtQ(v, "length", 0)).join(", ")})
      </Text>
    </Text>
  );
}
