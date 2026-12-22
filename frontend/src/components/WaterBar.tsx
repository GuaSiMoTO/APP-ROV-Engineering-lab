import {
  Alert,
  Button,
  Card,
  Group,
  Modal,
  NumberInput,
  Select,
  Stack,
  Text,
  Tooltip,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { IconCalculator } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { api, type EnvironmentPreset, type WaterChoice } from "../api/client";
import { fmt } from "../lib/units";

/** Agua con la que se calcula y, si se quiere, el BG mínimo y la profundidad. */
export function WaterBar(props: {
  environments: EnvironmentPreset[];
  water: WaterChoice | null;
  onWater: (w: WaterChoice) => void;
  /** Sin estas dos props no se muestra el BG mínimo. */
  bgMin?: number | null;
  onBgMin?: (v: number | null) => void;
  /** Sin estas dos props no se muestra la profundidad. */
  depth?: number;
  onDepth?: (v: number) => void;
  /** Profundidad de trabajo del ROV, para elegirla con un clic. */
  workingDepth?: number | null;
}) {
  const [calcOpen, calcHandlers] = useDisclosure(false);
  const custom = props.water !== null && "rho" in props.water;
  const value =
    props.water === null
      ? null
      : "environmentId" in props.water
        ? String(props.water.environmentId)
        : "custom";
  const working = props.workingDepth ?? null;
  return (
    <Card withBorder p="xs">
      <Group gap="md" align="flex-end">
        <Select
          size="xs"
          label="Agua"
          placeholder="Elige el agua"
          w={300}
          value={value}
          onChange={(v) => {
            if (v === "custom") props.onWater({ rho: 1000 });
            else if (v) props.onWater({ environmentId: Number(v) });
          }}
          data={[
            ...props.environments.map((e) => ({
              value: String(e.id),
              label: `${e.name} · ${e.water_density_kg_m3.toLocaleString("es-ES")} kg/m³`,
            })),
            { value: "custom", label: "Otra densidad…" },
          ]}
        />
        {custom && (
          <NumberInput
            size="xs"
            label="ρ [kg/m³]"
            w={120}
            decimalSeparator=","
            min={900}
            max={1100}
            value={(props.water as { rho: number }).rho}
            onChange={(v) => typeof v === "number" && v > 0 && props.onWater({ rho: v })}
          />
        )}
        <Tooltip label="Calcular la densidad con TEOS-10 a partir de salinidad y temperatura" withArrow>
          <Button size="xs" variant="subtle" leftSection={<IconCalculator size={14} />} onClick={calcHandlers.open}>
            TEOS-10
          </Button>
        </Tooltip>
        {props.onBgMin && (
          <Tooltip label="Si BG queda por debajo, el cálculo lo avisa" withArrow>
            <NumberInput
              size="xs"
              label="BG mínimo [mm]"
              w={130}
              min={0}
              decimalSeparator=","
              placeholder="sin mínimo"
              value={props.bgMin ?? ""}
              onChange={(v) => props.onBgMin?.(typeof v === "number" ? v : null)}
            />
          </Tooltip>
        )}
        {props.onDepth && (
          <Group gap={4} align="flex-end">
            <Tooltip
              label="Las espumas y carcasas con curva de compresión pierden volumen con la profundidad"
              withArrow
            >
              <NumberInput
                size="xs"
                label="Profundidad [m]"
                w={120}
                min={0}
                max={11000}
                decimalSeparator=","
                value={props.depth ?? 0}
                onChange={(v) => props.onDepth?.(typeof v === "number" && v >= 0 ? v : 0)}
              />
            </Tooltip>
            {working !== null && props.depth !== working && (
              <Button size="xs" variant="light" onClick={() => props.onDepth?.(working)}>
                De trabajo ({fmt(working, 0)} m)
              </Button>
            )}
            {(props.depth ?? 0) > 0 && (
              <Button size="xs" variant="subtle" onClick={() => props.onDepth?.(0)}>
                Superficie
              </Button>
            )}
          </Group>
        )}
      </Group>
      <WaterCalcModal
        opened={calcOpen}
        onClose={calcHandlers.close}
        depth={props.depth ?? 0}
        onUse={(rho) => {
          props.onWater({ rho: Math.round(rho * 100) / 100 });
          calcHandlers.close();
        }}
      />
    </Card>
  );
}

/** Densidad del agua con TEOS-10 (GSW) a partir de lo que se mide. */
function WaterCalcModal(props: {
  opened: boolean;
  onClose: () => void;
  depth: number;
  onUse: (rho: number) => void;
}) {
  const [salinity, setSalinity] = useState<number>(35);
  const [temperature, setTemperature] = useState<number>(15);
  const [depth, setDepth] = useState<number | null>(null);
  const [lat, setLat] = useState<number | null>(null);
  const [lon, setLon] = useState<number | null>(null);
  const usedDepth = depth ?? props.depth;
  const density = useQuery({
    queryKey: ["water-density", salinity, temperature, usedDepth, lat, lon],
    queryFn: () =>
      api.waterDensity({
        salinity,
        temperature_c: temperature,
        depth_m: usedDepth,
        latitude: lat,
        longitude: lon,
      }),
    enabled: props.opened,
    retry: false,
  });
  return (
    <Modal opened={props.opened} onClose={props.onClose} title="Densidad del agua (TEOS-10)" size="md">
      <Stack gap="xs">
        <Text size="sm" c="dimmed">
          Con la salinidad práctica del conductímetro (agua dulce = 0) y la temperatura del agua. A
          profundidad, la presión también aumenta la densidad.
        </Text>
        <Group grow>
          <NumberInput
            label="Salinidad [PSU]"
            decimalSeparator=","
            min={0}
            max={42}
            value={salinity}
            onChange={(v) => typeof v === "number" && setSalinity(v)}
          />
          <NumberInput
            label="Temperatura [°C]"
            decimalSeparator=","
            min={-2}
            max={40}
            value={temperature}
            onChange={(v) => typeof v === "number" && setTemperature(v)}
          />
          <NumberInput
            label="Profundidad [m]"
            decimalSeparator=","
            min={0}
            max={11000}
            value={usedDepth}
            onChange={(v) => setDepth(typeof v === "number" ? v : null)}
          />
        </Group>
        <Group grow>
          <NumberInput
            label="Latitud [°]"
            description="Opcional"
            decimalSeparator=","
            min={-90}
            max={90}
            value={lat ?? ""}
            onChange={(v) => setLat(typeof v === "number" ? v : null)}
          />
          <NumberInput
            label="Longitud [°]"
            description="Opcional"
            decimalSeparator=","
            min={-180}
            max={360}
            value={lon ?? ""}
            onChange={(v) => setLon(typeof v === "number" ? v : null)}
          />
        </Group>
        {density.error && <Alert color="red">{density.error.message}</Alert>}
        {density.data && (
          <Card withBorder p="sm">
            <Text size="xl" fw={700}>
              {fmt(density.data.density_kg_m3, 2)} kg/m³
            </Text>
            <Text size="xs" c="dimmed">
              {density.data.method} · salinidad absoluta {fmt(density.data.absolute_salinity_g_kg, 3)} g/kg ·
              presión {fmt(density.data.pressure_dbar, 1)} dbar
              {lat === null ? " · posición atlántica supuesta (cambia centésimas)" : ""}
            </Text>
          </Card>
        )}
        <Group justify="flex-end">
          <Button disabled={!density.data} onClick={() => density.data && props.onUse(density.data.density_kg_m3)}>
            Usar esta densidad
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
