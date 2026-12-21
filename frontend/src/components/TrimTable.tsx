import { Card, Group, SegmentedControl, Table, Text } from "@mantine/core";
import { useState } from "react";

import type { Result } from "../api/client";
import { fmt } from "../lib/units";

/** Componentes ordenados por cuánto contribuyen al cabeceo o a la escora (nivelado). */
export function TrimTable({
  result,
  selectedId,
  onSelect,
}: {
  result: Result;
  selectedId: number | null;
  onSelect: (id: number | null) => void;
}) {
  const [axis, setAxis] = useState<"pitch" | "heel">("pitch");
  const [showAll, setShowAll] = useState(false);
  const key = axis === "pitch" ? "pitch_moment_nm" : "heel_moment_nm";
  const rows = [...result.contributions].sort((a, b) => Math.abs(b[key]) - Math.abs(a[key]));
  const shown = showAll ? rows : rows.slice(0, 10);
  const max = Math.max(1e-9, ...rows.map((r) => Math.abs(r[key])));
  const total = rows.reduce((s, r) => s + r[key], 0);

  return (
    <Card withBorder p="sm">
      <Group justify="space-between" mb={4}>
        <Text size="xs" c="dimmed" tt="uppercase" fw={600}>
          Qué mueve el trimado
        </Text>
        <SegmentedControl
          size="xs"
          value={axis}
          onChange={(v) => setAxis(v as "pitch" | "heel")}
          data={[
            { label: "Cabeceo", value: "pitch" },
            { label: "Escora", value: "heel" },
          ]}
        />
      </Group>
      <Text size="xs" c="dimmed" mb={4}>
        Momentos respecto al CG con el ROV nivelado.{" "}
        {axis === "pitch" ? "+ levanta la proa." : "+ escora a estribor."} Las contribuciones se
        compensan entre sí: lo que inclina al ROV es el total.
      </Text>
      <Table verticalSpacing={2} fz="xs" className="num" highlightOnHover>
        <Table.Tbody>
          {shown.map((r, i) => {
            const v = r[key];
            const width = (Math.abs(v) / max) * 50;
            const id = r.component_id;
            return (
              <Table.Tr
                key={`${id ?? "l"}-${r.load_id ?? i}`}
                onClick={() => id !== null && onSelect(id)}
                style={{
                  cursor: id !== null ? "pointer" : undefined,
                  background: id !== null && id === selectedId ? "var(--mantine-color-yellow-1)" : undefined,
                }}
              >
                <Table.Td style={{ maxWidth: 150, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {r.name}
                </Table.Td>
                <Table.Td w={110}>
                  <div style={{ position: "relative", height: 10 }}>
                    <div style={{ position: "absolute", left: "50%", top: 0, bottom: 0, borderLeft: "1px solid #ccc" }} />
                    <div
                      style={{
                        position: "absolute",
                        top: 1,
                        height: 8,
                        left: v >= 0 ? "50%" : `${50 - width}%`,
                        width: `${width}%`,
                        background: v >= 0 ? "var(--mantine-color-blue-5)" : "var(--mantine-color-red-5)",
                      }}
                    />
                  </div>
                </Table.Td>
                <Table.Td ta="right" w={70}>
                  {fmt(v, 3, { sign: true })}
                </Table.Td>
              </Table.Tr>
            );
          })}
          <Table.Tr>
            <Table.Td fw={700}>TOTAL</Table.Td>
            <Table.Td />
            <Table.Td ta="right" fw={700}>
              {fmt(total, 3, { sign: true })}
            </Table.Td>
          </Table.Tr>
        </Table.Tbody>
      </Table>
      {rows.length > 10 && (
        <Text size="xs" c="blue" style={{ cursor: "pointer" }} onClick={() => setShowAll(!showAll)} mt={4}>
          {showAll ? "Ver solo los 10 principales" : `Ver los ${rows.length}`}
        </Text>
      )}
      <Text size="xs" c="dimmed" ta="right">
        N·m
      </Text>
    </Card>
  );
}
