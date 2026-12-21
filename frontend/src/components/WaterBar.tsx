import { Card, Group, NumberInput, Select, Tooltip } from "@mantine/core";

import type { EnvironmentPreset, WaterChoice } from "../api/client";

/** Agua con la que se calcula y, si se quiere, el BG mínimo que avisa. */
export function WaterBar(props: {
  environments: EnvironmentPreset[];
  water: WaterChoice | null;
  onWater: (w: WaterChoice) => void;
  /** Sin estas dos props no se muestra el BG mínimo. */
  bgMin?: number | null;
  onBgMin?: (v: number | null) => void;
}) {
  const custom = props.water !== null && "rho" in props.water;
  const value =
    props.water === null
      ? null
      : "environmentId" in props.water
        ? String(props.water.environmentId)
        : "custom";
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
            onChange={(v) =>
              typeof v === "number" && v > 0 && props.onWater({ rho: v })
            }
          />
        )}
        {props.onBgMin && (
          <Tooltip
            label="Si BG queda por debajo, el cálculo lo avisa"
            withArrow
          >
            <NumberInput
              size="xs"
              label="BG mínimo [mm]"
              w={130}
              min={0}
              decimalSeparator=","
              placeholder="sin mínimo"
              value={props.bgMin ?? ""}
              onChange={(v) =>
                props.onBgMin?.(typeof v === "number" ? v : null)
              }
            />
          </Tooltip>
        )}
      </Group>
    </Card>
  );
}
