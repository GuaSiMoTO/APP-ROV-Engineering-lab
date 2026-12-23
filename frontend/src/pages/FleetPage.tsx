// Comparar ROV (incremento 16): todos los ROV lado a lado con su balance, la calidad de sus
// datos y lo que les falta, de más trabajo a menos. La configuración de cada ROV es, por
// defecto, la última modificada con componentes; se puede elegir otra (se recuerda en este
// navegador).
import {
  Alert,
  Anchor,
  Badge,
  Breadcrumbs,
  Card,
  Group,
  List,
  Loader,
  Select,
  Stack,
  Table,
  Text,
  Title,
  Tooltip,
} from "@mantine/core";
import { useLocalStorage } from "@mantine/hooks";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";

import { api, type S } from "../api/client";
import { WaterBar } from "../components/WaterBar";
import { fmt } from "../lib/units";
import { useDepth, useWater } from "../lib/water";

type Row = S["FleetRow"];
type Issue = S["FleetIssue"];

export const FLEET_STATUS: Record<Row["status"], { label: string; color: string; help: string }> = {
  fix: { label: "Corregir", color: "red", help: "Volcaría o no cumple el objetivo de flotabilidad, cabeceo, escora o BG." },
  measure: {
    label: "Medir",
    color: "orange",
    help: "Cumple el objetivo, pero los datos no bastan: incertidumbre, masa estimada o sin validar con ensayos.",
  },
  ready: { label: "Listo", color: "teal", help: "Cumple el objetivo y los datos lo respaldan." },
  empty: { label: "Sin datos", color: "gray", help: "Ninguna configuración con componentes." },
};

function actionUrl(row: Row, issue: Issue): string {
  const cid = row.configuration?.id;
  if (issue.action === "questions") return "/preguntas";
  if (cid === undefined) return `/rovs/${row.rov_id}`;
  if (issue.action === "solver") return `/configurations/${cid}/solver`;
  if (issue.action === "measure") return `/configurations/${cid}/medir`;
  return `/configurations/${cid}`;
}

const ACTION_LABEL: Record<Issue["action"], string> = {
  configuration: "ver la configuración",
  solver: "solver",
  measure: "medir en taller",
  test: "registrar un ensayo",
  questions: "preguntas",
  import: "importar",
};

export function FleetPage() {
  const [water, setWater] = useWater();
  const [depth, setDepth] = useDepth();
  const [picks, setPicks] = useLocalStorage<Record<string, number>>({ key: "rovlab.fleetPick", defaultValue: {} });
  const environments = useQuery({ queryKey: ["environments"], queryFn: api.environments });
  const pickIds = Object.values(picks);
  const fleet = useQuery({
    queryKey: ["fleet", water, depth, pickIds],
    queryFn: () => api.fleet(water!, depth, pickIds),
    enabled: water !== null,
    placeholderData: (previous) => previous,
  });
  const rows = fleet.data?.rows ?? [];
  const counts = rows.reduce<Record<string, number>>((acc, r) => ({ ...acc, [r.status]: (acc[r.status] ?? 0) + 1 }), {});

  return (
    <Stack gap="sm" maw={1500} mx="auto">
      <Breadcrumbs>
        <Anchor component={Link} to="/">
          ROV
        </Anchor>
        <Text>Comparar ROV</Text>
      </Breadcrumbs>
      <Group justify="space-between" align="flex-end">
        <Title order={3}>Comparar ROV</Title>
        <Group gap="xs">
          {(Object.keys(FLEET_STATUS) as Row["status"][])
            .filter((s) => counts[s])
            .map((s) => (
              <Tooltip key={s} label={FLEET_STATUS[s].help} multiline w={260}>
                <Badge color={FLEET_STATUS[s].color} variant="light" size="lg">
                  {FLEET_STATUS[s].label}: {counts[s]}
                </Badge>
              </Tooltip>
            ))}
          {fleet.isFetching && <Loader size="xs" />}
        </Group>
      </Group>
      <WaterBar
        environments={environments.data ?? []}
        water={water}
        onWater={setWater}
        depth={depth}
        onDepth={setDepth}
      />
      {water === null && <Alert color="orange">Elige el agua para calcular.</Alert>}
      {fleet.error && <Alert color="red">{fleet.error.message}</Alert>}
      {fleet.data && rows.length === 0 && <Alert color="blue">Todavía no hay ningún ROV.</Alert>}
      {rows.length > 0 && (
        <Card withBorder p={0}>
          <Table.ScrollContainer minWidth={1250}>
            <Table verticalSpacing="sm" className="fleet-table">
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>ROV</Table.Th>
                  <Table.Th>Configuración</Table.Th>
                  <Table.Th>Estado</Table.Th>
                  <Table.Th ta="right">Neta ± 2σ</Table.Th>
                  <Table.Th ta="right">Proa arriba</Table.Th>
                  <Table.Th ta="right">Escora</Table.Th>
                  <Table.Th ta="right">BG</Table.Th>
                  <Table.Th ta="right">Masa estimada</Table.Th>
                  <Table.Th>Ensayos</Table.Th>
                  <Table.Th>Qué falta</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {rows.map((row) => (
                  <FleetTableRow
                    key={row.rov_id}
                    row={row}
                    onPick={(id) =>
                      setPicks((old) => {
                        const next = { ...old };
                        if (id === null) delete next[String(row.rov_id)];
                        else next[String(row.rov_id)] = id;
                        return next;
                      })
                    }
                  />
                ))}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
        </Card>
      )}
      {fleet.data && (
        <Text size="xs" c="dimmed">
          {fleet.data.environment.name} (ρ = {fmt(fleet.data.environment.water_density_kg_m3, 1)} kg/m³)
          {fleet.data.depth_m > 0 ? ` a ${fmt(fleet.data.depth_m, 0)} m` : ""}. Las bandas ± 2σ salen de un Monte Carlo
          de {fleet.data.samples.toLocaleString("es-ES")} muestras por ROV. El objetivo es el del solver de cada ROV o, si
          no tiene, el de por defecto: neta de +0,05 a +0,30 kg y ±1° de cabeceo y escora. Se ordena de más trabajo a
          menos: primero lo que hay que corregir, después lo que hay que medir.
        </Text>
      )}
    </Stack>
  );
}

function FleetTableRow({ row, onPick }: { row: Row; onPick: (id: number | null) => void }) {
  const f = row.figures;
  const status = FLEET_STATUS[row.status];
  const o = row.objective;
  const att = f?.attitude;
  const deg = (v: number, band: number | null | undefined) =>
    `${fmt(v, 1, { sign: true })}°${band != null ? ` ± ${fmt(band, 1)}` : ""}`;
  return (
    <Table.Tr className={`fleet-row fleet-${row.status}`}>
      <Table.Td>
        <Anchor component={Link} to={`/rovs/${row.rov_id}`} fw={600}>
          {row.code}
        </Anchor>
        <Text size="xs" c="dimmed">
          {row.name}
          {row.rov_type ? ` · ${row.rov_type}` : ""}
        </Text>
      </Table.Td>
      <Table.Td w={240}>
        {row.configurations.length > 0 ? (
          <Stack gap={2}>
            <Select
              size="xs"
              aria-label={`Configuración de ${row.code}`}
              value={row.configuration ? String(row.configuration.id) : null}
              data={row.configurations.map((c) => ({
                value: String(c.id),
                label: `${c.name}${c.status === "frozen" ? " 🔒" : ""}${c.components ? "" : " (vacía)"}`,
              }))}
              allowDeselect={false}
              onChange={(v) => v && onPick(Number(v))}
            />
            {row.picked ? (
              <Anchor size="xs" component="button" onClick={() => onPick(null)}>
                Usar la última modificada
              </Anchor>
            ) : (
              <Text size="xs" c="dimmed">
                la última modificada
              </Text>
            )}
          </Stack>
        ) : (
          <Text size="xs" c="dimmed">
            ninguna
          </Text>
        )}
      </Table.Td>
      <Table.Td>
        <Tooltip label={status.help} multiline w={260}>
          <Badge color={status.color}>{status.label}</Badge>
        </Tooltip>
      </Table.Td>
      <Table.Td ta="right" className="num">
        {f ? (
          <Stack gap={0} align="flex-end">
            <Text
              size="sm"
              fw={600}
              c={f.net_buoyancy_kg < o.net_buoyancy_min_kg || f.net_buoyancy_kg > o.net_buoyancy_max_kg ? "red.8" : undefined}
            >
              {fmt(f.net_buoyancy_kg, 3, { sign: true })} kg
            </Text>
            <Text size="xs" c="dimmed">
              ± {fmt(f.net_buoyancy_2sigma_kg, 3)}
            </Text>
            {f.buoyancy_inconclusive && (
              <Badge size="xs" color="orange" variant="light">
                no concluyente
              </Badge>
            )}
          </Stack>
        ) : (
          "—"
        )}
      </Table.Td>
      <Table.Td ta="right" className="num">
        {att ? (
          <Text size="sm" c={Math.abs(att.bow_up_deg) > o.pitch_tolerance_deg ? "red.8" : undefined}>
            {deg(att.bow_up_deg, f?.bow_up_2sigma_deg)}
          </Text>
        ) : f ? (
          <Text size="sm" c="red.8">
            vuelca
          </Text>
        ) : (
          "—"
        )}
      </Table.Td>
      <Table.Td ta="right" className="num">
        {att ? (
          <Text size="sm" c={Math.abs(att.heel_starboard_deg) > o.roll_tolerance_deg ? "red.8" : undefined}>
            {deg(att.heel_starboard_deg, f?.heel_2sigma_deg)}
          </Text>
        ) : (
          "—"
        )}
      </Table.Td>
      <Table.Td ta="right" className="num">
        {f ? `${fmt(f.bg_m * 1000, 1)} mm` : "—"}
      </Table.Td>
      <Table.Td ta="right" className="num">
        {f ? (
          <Text size="sm" c={f.estimated_mass_fraction > 0.1 ? "orange.8" : undefined}>
            {fmt(f.estimated_mass_fraction * 100, 0)} %
          </Text>
        ) : (
          "—"
        )}
      </Table.Td>
      <Table.Td>
        <Text size="sm">
          {row.validated ? (
            <Badge color="teal" variant="light">
              validado
            </Badge>
          ) : row.tests === 0 ? (
            "ninguno"
          ) : (
            `${row.tests} · ${row.validated_configurations} de 2 config.`
          )}
        </Text>
      </Table.Td>
      <Table.Td maw={420}>
        {row.issues.length === 0 ? (
          <Text size="sm" c="teal.8">
            Nada: cumple y está validado.
          </Text>
        ) : (
          <List size="xs" spacing={2} className="fleet-issues">
            {row.issues.map((issue) => (
              <List.Item key={issue.code} c={issue.severity === "info" ? "dimmed" : undefined}>
                {issue.text}{" "}
                <Anchor component={Link} to={actionUrl(row, issue)} size="xs">
                  → {ACTION_LABEL[issue.action]}
                </Anchor>
              </List.Item>
            ))}
          </List>
        )}
      </Table.Td>
    </Table.Tr>
  );
}
