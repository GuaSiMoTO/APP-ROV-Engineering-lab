import { Card, Group, SegmentedControl, SimpleGrid, Text } from "@mantine/core";
import { useMemo, useState } from "react";

import type { Component, Contribution, Result, Vec3 } from "../api/client";
import { TYPE_LABEL } from "../lib/labels";
import { fmt } from "../lib/units";

// Proyecciones (marco del ROV: X proa, Y babor, Z arriba), en coordenadas de pantalla
// (u a la derecha, v hacia arriba):
//  · Perfil, visto desde estribor: u = X (proa a la derecha), v = Z.
//  · Planta, vista desde arriba:   u = X, v = Y (babor arriba).
//  · Alzado, visto desde popa:     u = −Y (babor a la izquierda), v = Z.
type View = "profile" | "plan" | "stern";
const PROJECT: Record<View, (p: Vec3) => [number, number]> = {
  profile: (p) => [p[0], p[2]],
  plan: (p) => [p[0], p[1]],
  stern: (p) => [-p[1], p[2]],
};
const TITLES: Record<View, string> = {
  profile: "Perfil (desde estribor)",
  plan: "Planta (desde arriba)",
  stern: "Alzado (desde popa)",
};
const AXIS_LABELS: Record<View, [string, string, string, string]> = {
  // [izquierda, derecha, abajo, arriba]
  profile: ["popa", "proa", "abajo", "arriba"],
  plan: ["popa", "proa", "estribor", "babor"],
  stern: ["babor", "estribor", "abajo", "arriba"],
};

const W = 420;
const H = 260;
const PAD = 26;

interface Props {
  components: Component[];
  contributions: Map<number, Contribution>;
  result: Result | null;
  selectedId: number | null;
  onSelect: (id: number | null) => void;
}

export function RovViews(props: Props) {
  const [mode, setMode] = useState<"level" | "rest">("level");
  const installed = props.components.filter((c) => c.installed);
  const maxMass = Math.max(1e-6, ...installed.map((c) => c.mass_kg * c.quantity));

  return (
    <Card withBorder p="sm">
      <Group justify="space-between" mb={6}>
        <Text size="xs" c="dimmed" tt="uppercase" fw={600}>
          Vistas
        </Text>
        <Group gap="md">
          <Legend />
          <SegmentedControl
            className="no-print"
            size="xs"
            value={mode}
            onChange={(v) => setMode(v as "level" | "rest")}
            data={[
              { label: "Nivelado", value: "level" },
              { label: "En reposo", value: "rest", disabled: !props.result?.attitude },
            ]}
          />
        </Group>
      </Group>
      <SimpleGrid cols={{ base: 1, md: 3 }} spacing="xs" className="rov-views-grid">
        {(["profile", "plan", "stern"] as const).map((view) => (
          <ViewSvg key={view} view={view} mode={mode} maxMass={maxMass} {...props} />
        ))}
      </SimpleGrid>
    </Card>
  );
}

function Legend() {
  return (
    <Group gap={10}>
      <Group gap={4}>
        <svg width={12} height={12}>
          <circle cx={6} cy={6} r={5} fill="var(--mantine-color-blue-4)" />
        </svg>
        <Text size="xs">flota</Text>
      </Group>
      <Group gap={4}>
        <svg width={12} height={12}>
          <circle cx={6} cy={6} r={5} fill="var(--mantine-color-red-4)" />
        </svg>
        <Text size="xs">pesa</Text>
      </Group>
      <Group gap={4}>
        <svg width={14} height={14}>
          <CgMarker x={7} y={7} r={6} />
        </svg>
        <Text size="xs">CG</Text>
      </Group>
      <Group gap={4}>
        <svg width={14} height={14}>
          <CbMarker x={7} y={7} r={6} />
        </svg>
        <Text size="xs">CB</Text>
      </Group>
    </Group>
  );
}

function CgMarker({ x, y, r }: { x: number; y: number; r: number }) {
  return (
    <g>
      <circle cx={x} cy={y} r={r} fill="white" stroke="black" strokeWidth={1.3} />
      <path d={`M${x},${y - r} A${r},${r} 0 0 1 ${x + r},${y} L${x},${y} Z`} fill="black" />
      <path d={`M${x},${y + r} A${r},${r} 0 0 1 ${x - r},${y} L${x},${y} Z`} fill="black" />
    </g>
  );
}

function CbMarker({ x, y, r }: { x: number; y: number; r: number }) {
  return (
    <g>
      <circle cx={x} cy={y} r={r} fill="white" stroke="var(--mantine-color-blue-8)" strokeWidth={1.6} />
      <path
        d={`M${x - r},${y} H${x + r} M${x},${y - r} V${y + r}`}
        stroke="var(--mantine-color-blue-8)"
        strokeWidth={1.3}
      />
    </g>
  );
}

function niceStep(rangeMm: number): number {
  const raw = rangeMm / 5;
  const pow = 10 ** Math.floor(Math.log10(raw));
  const n = raw / pow;
  return (n < 1.5 ? 1 : n < 3.5 ? 2 : n < 7.5 ? 5 : 10) * pow;
}

function ViewSvg({
  view,
  mode,
  maxMass,
  components,
  contributions,
  result,
  selectedId,
  onSelect,
}: Props & { view: View; mode: "level" | "rest"; maxMass: number }) {
  const project = PROJECT[view];
  const installed = components.filter((c) => c.installed);

  const geometry = useMemo(() => {
    const pts: [number, number][] = installed.flatMap((c) => [
      project(c.cg_m as Vec3),
      project((c.cb_m ?? c.cg_m) as Vec3),
    ]);
    if (result) pts.push(project(result.cg_m as Vec3), project(result.cb_m as Vec3));
    if (pts.length === 0) pts.push([-0.1, -0.1], [0.1, 0.1]);
    let [umin, umax, vmin, vmax] = [Infinity, -Infinity, Infinity, -Infinity];
    for (const [u, v] of pts) {
      umin = Math.min(umin, u);
      umax = Math.max(umax, u);
      vmin = Math.min(vmin, v);
      vmax = Math.max(vmax, v);
    }
    const span = Math.max(umax - umin, vmax - vmin, 0.05);
    const margin = span * 0.12;
    umin -= margin;
    umax += margin;
    vmin -= margin;
    vmax += margin;
    const scale = Math.min((W - 2 * PAD) / (umax - umin), (H - 2 * PAD) / (vmax - vmin));
    const cu = (umin + umax) / 2;
    const cv = (vmin + vmax) / 2;
    const toScreen = (u: number, v: number): [number, number] => [
      W / 2 + (u - cu) * scale,
      H / 2 - (v - cv) * scale,
    ];
    return { toScreen, scale, umin, umax, vmin, vmax };
  }, [installed, project, result]);

  const { toScreen, scale } = geometry;
  const radius = (mass: number) => 3 + 13 * Math.cbrt(mass / maxMass);

  // Rotación en reposo alrededor del CG (SVG: ángulo positivo = horario)
  let rotation = 0;
  if (mode === "rest" && result?.attitude) {
    if (view === "profile") rotation = -result.attitude.bow_up_deg;
    if (view === "stern") rotation = result.attitude.heel_starboard_deg;
  }
  const cgScreen = result ? toScreen(...project(result.cg_m as Vec3)) : toScreen(0, 0);
  const transform = rotation ? `rotate(${rotation} ${cgScreen[0]} ${cgScreen[1]})` : undefined;

  // Rejilla en mm
  const stepM = niceStep(((geometry.umax - geometry.umin) * 1000) / 1) / 1000;
  const gridLines: React.ReactNode[] = [];
  for (let u = Math.ceil(geometry.umin / stepM) * stepM; u <= geometry.umax; u += stepM) {
    const [x] = toScreen(u, 0);
    gridLines.push(<line key={`u${u}`} x1={x} x2={x} y1={0} y2={H} stroke="#eee" />);
  }
  for (let v = Math.ceil(geometry.vmin / stepM) * stepM; v <= geometry.vmax; v += stepM) {
    const [, y] = toScreen(0, v);
    gridLines.push(<line key={`v${v}`} x1={0} x2={W} y1={y} y2={y} stroke="#eee" />);
  }
  const [ox, oy] = toScreen(0, 0);
  const labels = AXIS_LABELS[view];

  const sorted = [...installed].sort((a, b) => b.mass_kg * b.quantity - a.mass_kg * a.quantity);

  return (
    <div>
      <Text size="xs" fw={600} ta="center">
        {TITLES[view]}
      </Text>
      <svg
        className="rov-view"
        viewBox={`0 0 ${W} ${H}`}
        width="100%"
        style={{ background: "white", border: "1px solid var(--mantine-color-gray-3)", borderRadius: 4 }}
        onClick={() => onSelect(null)}
      >
        {gridLines}
        <line x1={0} x2={W} y1={oy} y2={oy} stroke="#ccc" />
        <line x1={ox} x2={ox} y1={0} y2={H} stroke="#ccc" />
        <text x={4} y={H / 2 - 4} fontSize={10} fill="#999">
          ← {labels[0]}
        </text>
        <text x={W - 4} y={H / 2 - 4} fontSize={10} fill="#999" textAnchor="end">
          {labels[1]} →
        </text>
        <text x={W / 2 + 4} y={H - 4} fontSize={10} fill="#999">
          {labels[2]}
        </text>
        <text x={W / 2 + 4} y={11} fontSize={10} fill="#999">
          {labels[3]}
        </text>
        <text x={W - 4} y={H - 4} fontSize={9} fill="#bbb" textAnchor="end">
          rejilla {fmt(stepM * 1000, 0)} mm
        </text>

        {rotation !== 0 && (
          <line
            x1={0}
            x2={W}
            y1={cgScreen[1]}
            y2={cgScreen[1]}
            stroke="var(--mantine-color-cyan-5)"
            strokeDasharray="5 4"
          />
        )}

        <g transform={transform}>
          {sorted.map((c) => {
            const [x, y] = toScreen(...project(c.cg_m as Vec3));
            const contribution = contributions.get(c.id);
            const net = contribution?.net_buoyancy_kg ?? 0;
            const selected = c.id === selectedId;
            const fill = net >= 0 ? "var(--mantine-color-blue-4)" : "var(--mantine-color-red-4)";
            return (
              <g
                key={c.id}
                className="component"
                onClick={(e) => {
                  e.stopPropagation();
                  onSelect(c.id);
                }}
              >
                <title>
                  {`${c.name}${c.quantity > 1 ? ` ×${c.quantity}` : ""} · ${TYPE_LABEL[c.displacement_type]}\n` +
                    `masa ${fmt(c.mass_kg * c.quantity, 3)} kg · flot. neta ${fmt(net, 3, { sign: true })} kg\n` +
                    `CG (${c.cg_m.map((v) => fmt(v * 1000, 0)).join(", ")}) mm`}
                </title>
                <circle
                  cx={x}
                  cy={y}
                  r={radius(c.mass_kg * c.quantity)}
                  fill={fill}
                  fillOpacity={selected ? 0.9 : 0.45}
                  stroke={selected ? "black" : net >= 0 ? "var(--mantine-color-blue-8)" : "var(--mantine-color-red-8)"}
                  strokeWidth={selected ? 2.5 : 1}
                />
                {selected && (
                  <text x={x + radius(c.mass_kg) + 3} y={y - 3} fontSize={11} fontWeight={600}>
                    {c.name}
                  </text>
                )}
              </g>
            );
          })}

          {result && (
            <>
              {(() => {
                const [gx, gy] = toScreen(...project(result.cg_m as Vec3));
                const [bx, by] = toScreen(...project(result.cb_m as Vec3));
                const far = Math.hypot(bx - gx, by - gy) > 2;
                return (
                  <>
                    {far && (
                      <line x1={gx} y1={gy} x2={bx} y2={by} stroke="var(--mantine-color-blue-8)" strokeWidth={1.5} />
                    )}
                    <CbMarker x={bx} y={by} r={6} />
                    <CgMarker x={gx} y={gy} r={6} />
                  </>
                );
              })()}
            </>
          )}
        </g>
      </svg>
      {scale > 0 && result && view !== "plan" && mode === "rest" && rotation !== 0 && (
        <Text size="xs" c="dimmed" ta="center">
          línea discontinua: horizontal real
        </Text>
      )}
    </div>
  );
}
