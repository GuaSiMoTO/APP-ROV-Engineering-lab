import { Alert, Badge, Card, Divider, Group, List, Stack, Table, Text, Title, Tooltip } from "@mantine/core";

import type { Notice, Result, Uncertainty } from "../api/client";
import { SEVERITY_COLOR, SEVERITY_LABEL } from "../lib/labels";
import { fmt, fmtQ } from "../lib/units";
import { pm } from "./UncertaintyCard";

const LEVEL_DEG = 0.05;

function Row({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <Group justify="space-between" gap="xs" wrap="nowrap">
      <Tooltip label={hint} disabled={!hint} multiline w={260}>
        <Text size="sm" c="dimmed">
          {label}
        </Text>
      </Tooltip>
      <Text size="sm" className="num" fw={500}>
        {value}
      </Text>
    </Group>
  );
}

export function pitchText(deg: number): string {
  if (Math.abs(deg) < LEVEL_DEG) return "Nivelado en cabeceo";
  return deg > 0
    ? `Proa ARRIBA ${fmt(deg, 1)}° (la popa cae)`
    : `Proa ABAJO ${fmt(-deg, 1)}° (la proa cae)`;
}

export function heelText(deg: number): string {
  if (Math.abs(deg) < LEVEL_DEG) return "Sin escora";
  return deg > 0 ? `Escora a ESTRIBOR ${fmt(deg, 1)}°` : `Escora a BABOR ${fmt(-deg, 1)}°`;
}

interface Props {
  result: Result;
  /** Monte Carlo; null mientras se calcula o si ha fallado. */
  uncertainty: Uncertainty | null;
}

export function ResultsPanel({ result, uncertainty: u }: Props) {
  const net = result.net_buoyancy_kg;
  const floats = net > 0;
  const inconclusive = u?.buoyancy_inconclusive ?? false;
  const att = result.attitude;
  const notices: Notice[] = [...result.notices, ...result.quality_notices];

  return (
    <Stack gap="sm">
      <Card withBorder>
        <Text size="xs" c="dimmed" tt="uppercase" fw={600}>
          Flotabilidad neta{(result.depth_m ?? 0) > 0 ? ` a ${fmt(result.depth_m ?? 0, 0)} m` : ""}
        </Text>
        <Group align="baseline" gap="xs">
          <Title order={2} className="num" c={floats ? "blue.8" : "red.8"}>
            {fmt(net, 3, { sign: true })} kg
          </Title>
          <Text className="num" c="dimmed">
            {pm(u?.net_buoyancy_kg, 3)}
          </Text>
          {inconclusive ? (
            <Tooltip
              label="La banda ± 2σ incluye el cero: con la incertidumbre de los datos no se sabe si flota o se hunde."
              multiline
              w={260}
            >
              <Badge color="orange" variant="light">
                no concluyente
              </Badge>
            </Tooltip>
          ) : (
            <Badge color={Math.abs(net) < 0.005 ? "gray" : floats ? "blue" : "red"} variant="light">
              {Math.abs(net) < 0.005 ? "neutro" : floats ? "flota" : "se hunde"}
            </Badge>
          )}
        </Group>
        <Text size="xs" c="dimmed">
          {fmt(result.net_force_n, 2, { sign: true })} N · {result.environment.name} (ρ ={" "}
          {fmt(result.environment.water_density_kg_m3, 1)} kg/m³)
        </Text>
        <Divider my="xs" />
        <Row label="Masa total" value={`${fmt(result.total_mass_kg, 3)} kg`} />
        <Row label="Volumen desplazado" value={`${fmtQ(result.displaced_volume_m3, "volume", 3)} L`} />
        <Row label="Empuje" value={`${fmt(result.buoyancy_n, 2)} N`} />
        <Row label="Peso" value={`${fmt(result.weight_n, 2)} N`} />
        {result.external_force_n !== 0 && (
          <Row label="Cargas externas" value={`${fmt(result.external_force_n, 2, { sign: true })} N`} />
        )}
      </Card>

      <Card withBorder>
        <Text size="xs" c="dimmed" tt="uppercase" fw={600} mb={4}>
          Actitud en reposo (totalmente sumergido)
        </Text>
        {att ? (
          <>
            <Text fw={600}>
              {pitchText(att.bow_up_deg)}
              <Uncert band={u?.bow_up_deg} unit="°" doubtful={u?.pitch_sign_inconclusive} />
            </Text>
            <Text fw={600}>
              {heelText(att.heel_starboard_deg)}
              <Uncert band={u?.heel_starboard_deg} unit="°" doubtful={u?.heel_sign_inconclusive} />
            </Text>
          </>
        ) : (
          <Text c="red" fw={600}>
            Sin actitud estable (ver avisos)
          </Text>
        )}
        <Divider my="xs" />
        <Row
          label="BG"
          value={`${fmtQ(result.bg_m, "length", 1)}${pm(u?.bg_m, 1, 1000)} mm`}
          hint="Distancia del CG al CB. Cuanto mayor, más estable y menos se inclina por un mismo desequilibrio."
        />
        <Row
          label="Rigidez K"
          value={
            result.righting_stiffness_nm_per_rad === null
              ? "—"
              : `${fmt(result.righting_stiffness_nm_per_rad, 2)} N·m/rad`
          }
          hint="Momento que endereza por radián de inclinación (K = B·BG)."
        />
      </Card>

      <Card withBorder p="sm">
        <Text size="xs" c="dimmed" tt="uppercase" fw={600} mb={4}>
          Centros [mm]
        </Text>
        <Table withRowBorders={false} verticalSpacing={2} className="num">
          <Table.Thead>
            <Table.Tr>
              <Table.Th />
              <Table.Th ta="right">X proa</Table.Th>
              <Table.Th ta="right">Y babor</Table.Th>
              <Table.Th ta="right">Z arriba</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {(
              [
                ["CG", result.cg_m, false],
                ["CB", result.cb_m, false],
                ["CB − CG", result.cb_minus_cg_m, true],
              ] as const
            ).map(([label, v, sign]) => (
              <Table.Tr key={label}>
                <Table.Td fw={600}>{label}</Table.Td>
                {v.map((x, i) => (
                  <Table.Td key={i} ta="right">
                    {fmtQ(x, "length", 1, { sign })}
                  </Table.Td>
                ))}
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Card>

      {notices.length > 0 && <Notices notices={notices} />}

      <Text size="xs" c="dimmed">
        Motor {result.engine_version} · huella {result.input_hash.slice(0, 12)}
      </Text>
    </Stack>
  );
}

function Uncert(props: { band: Uncertainty["bg_m"] | null | undefined; unit: string; doubtful?: boolean }) {
  const text = pm(props.band, 1);
  if (!text) return null;
  return (
    <Text span size="sm" c="dimmed" fw={400} className="num">
      {text}
      {props.unit}
      {props.doubtful && (
        <Text span size="xs" c="orange.8" fw={600}>
          {" "}
          (el sentido no es seguro)
        </Text>
      )}
    </Text>
  );
}

export function Notices({ notices }: { notices: Notice[] }) {
  // Agrupa avisos con el mismo código (p. ej. «CB = CG» de varios componentes)
  const groups = new Map<string, Notice[]>();
  for (const n of notices) groups.set(n.code, [...(groups.get(n.code) ?? []), n]);
  const order = { critical: 0, warning: 1, info: 2 } as const;
  const sorted = [...groups.values()].sort(
    (a, b) => order[a[0]!.severity] - order[b[0]!.severity],
  );
  return (
    <Stack gap={6}>
      {sorted.map((group) => {
        const first = group[0]!;
        return (
          <Alert
            key={first.code}
            color={SEVERITY_COLOR[first.severity]}
            variant="light"
            p="xs"
            title={
              <Text size="xs" fw={700}>
                {SEVERITY_LABEL[first.severity]}
                {group.length > 1 ? ` · ${group.length}` : ""}
              </Text>
            }
          >
            {group.length === 1 ? (
              <Text size="xs">
                {first.subject ? <b>{first.subject}: </b> : null}
                {first.message}
              </Text>
            ) : (
              <List size="xs" spacing={2}>
                {group.map((n, i) => (
                  <List.Item key={i}>
                    {n.subject ? <b>{n.subject}: </b> : null}
                    {n.message}
                  </List.Item>
                ))}
              </List>
            )}
          </Alert>
        );
      })}
    </Stack>
  );
}
