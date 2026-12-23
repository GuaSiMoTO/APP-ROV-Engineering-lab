import { Anchor, Card, Group, Progress, Stack, Table, Text, Tooltip, UnstyledButton } from "@mantine/core";

import { Link } from "react-router";

import type { Band, Sensitivity, Uncertainty } from "../api/client";
import { fmt } from "../lib/units";

const VARIABLE_LABEL: Record<Sensitivity["variable"], string> = {
  mass: "la masa",
  volume: "el volumen",
  position: "la posición",
};

/** «± 0,123» a partir de la σ de una banda (2σ), o cadena vacía si no hay dispersión útil. */
export function pm(band: Band | null | undefined, decimals: number, scale = 1): string {
  if (!band || !Number.isFinite(band.sigma) || band.sigma === 0) return "";
  return ` ± ${fmt(2 * band.sigma * scale, decimals)}`;
}

const pct = (x: number) => `${fmt(100 * x, 0)} %`;

interface Props {
  uncertainty: Uncertainty;
  selectedId: number | null;
  onSelect: (id: number) => void;
  /** Enlace a «Medir en taller» (plan de medidas). */
  measureUrl?: string;
}

export function UncertaintyCard({ uncertainty: u, selectedId, onSelect, measureUrl }: Props) {
  // Solo lo que pesa al menos un 0,5 % en alguna de las dos magnitudes
  const top = u.sensitivity
    .filter((s) => s.net_buoyancy_share >= 0.005 || s.pitch_share >= 0.005)
    .slice(0, 6);
  const defaults = u.sigmas.filter((s) => s.mass_default || s.volume_default || s.position_default).length;
  const first = top[0];

  return (
    <Card withBorder p="sm">
      <Text size="xs" c="dimmed" tt="uppercase" fw={600} mb={4}>
        Qué medir para reducir la incertidumbre
      </Text>
      {first ? (
        <Text size="sm" mb={6}>
          Lo que más reduce la incertidumbre es medir {VARIABLE_LABEL[first.variable]} de{" "}
          <b>{first.name}</b>.
        </Text>
      ) : (
        <Text size="sm" c="dimmed">
          Sin incertidumbre apreciable.
        </Text>
      )}
      {top.length > 0 && (
        <Table withRowBorders={false} verticalSpacing={2} fz="xs">
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Dato</Table.Th>
              <Table.Th w={86}>
                <Tooltip label="Parte de la varianza de la flotabilidad neta" withArrow>
                  <span>Flotab.</span>
                </Tooltip>
              </Table.Th>
              <Table.Th w={86}>
                <Tooltip label="Parte de la varianza del cabeceo" withArrow>
                  <span>Cabeceo</span>
                </Tooltip>
              </Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {top.map((s) => (
              <Table.Tr
                key={`${s.component_id}-${s.variable}`}
                bg={s.component_id === selectedId ? "blue.0" : undefined}
              >
                <Table.Td>
                  <UnstyledButton onClick={() => s.component_id !== null && onSelect(s.component_id)} fz="xs">
                    {s.name} <Text span c="dimmed" fz="xs">· {VARIABLE_LABEL[s.variable]}</Text>
                  </UnstyledButton>
                </Table.Td>
                <Table.Td>
                  <Share value={s.net_buoyancy_share} />
                </Table.Td>
                <Table.Td>
                  <Share value={s.pitch_share} />
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
      <Stack gap={0} mt={6}>
        <Text size="xs" c="dimmed">
          Monte Carlo con {u.samples.toLocaleString("es-ES")} muestras; las bandas son ± 2σ.
        </Text>
        {defaults > 0 && (
          <Text size="xs" c="dimmed">
            {defaults} de {u.sigmas.length} componentes usan σ por defecto según la fuente del
            dato (medido &lt; CAD &lt; fabricante &lt; estimado).
          </Text>
        )}
        {measureUrl && first && (
          <Anchor component={Link} to={measureUrl} size="xs" mt={4} className="no-print">
            Plan de medidas y modo taller →
          </Anchor>
        )}
        {u.unstable_fraction > 0.001 && (
          <Text size="xs" c="red">
            En el {pct(u.unstable_fraction)} de las muestras el CB no queda por encima del CG.
          </Text>
        )}
      </Stack>
    </Card>
  );
}

function Share({ value }: { value: number }) {
  return (
    <Group gap={4} wrap="nowrap">
      <Progress value={100 * value} w={30} size="sm" />
      <Text fz="xs" className="num" style={{ whiteSpace: "nowrap" }}>
        {pct(value)}
      </Text>
    </Group>
  );
}
