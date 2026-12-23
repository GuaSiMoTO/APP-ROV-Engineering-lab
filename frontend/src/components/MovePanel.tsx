// Panel de «Mover piezas» en la vista 3D (incremento 13): la pieza seleccionada con su
// desplazamiento en mm (para afinar lo arrastrado o escribirlo), el efecto al momento en la
// actitud, el BG y el CG, la lista de piezas movidas y «Guardar como escenario».
// «Nivelar con esta pieza» (incremento 14) calcula dónde ponerla para dejar el ROV a 0°.
import {
  ActionIcon,
  Alert,
  Button,
  Group,
  Modal,
  NumberInput,
  SegmentedControl,
  SimpleGrid,
  Stack,
  Table,
  Text,
  Textarea,
  TextInput,
  Paper,
  Tooltip,
  UnstyledButton,
} from "@mantine/core";
import { useLocalStorage } from "@mantine/hooks";
import { IconArrowBackUp, IconDeviceFloppy, IconScale } from "@tabler/icons-react";
import { useMutation } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router";

import { api, type Configuration } from "../api/client";
import { notifyError, notifyOk } from "../lib/notify";
import type { LevelAxes, LevelFailure, LevelPlan, Statics, Vec } from "../lib/statics";
import { fmt } from "../lib/units";

const AXES = ["X proa", "Y babor", "Z arriba"] as const;

/** «(+80, 0, −5) mm» (o con `decimals`, «(+22,4, +10,2, 0,0) mm»). */
export function shiftText(v: Vec, decimals = 0): string {
  return `(${v.map((x) => fmt(x * 1000, decimals, { sign: true })).join(", ")}) mm`;
}

function Row(props: { label: string; before: string; after: string }) {
  const changed = props.before !== props.after;
  return (
    <Table.Tr>
      <Table.Td c="dimmed">{props.label}</Table.Td>
      <Table.Td ta="right" c={changed ? "dimmed" : undefined}>
        {props.before}
      </Table.Td>
      <Table.Td ta="right" fw={changed ? 700 : undefined}>
        {changed ? props.after : "="}
      </Table.Td>
    </Table.Tr>
  );
}

export function MovePanel(props: {
  config: Configuration;
  shifts: Map<number, Vec>;
  onShift: (id: number, v: Vec | null) => void;
  onReset: () => void;
  selectedId: number | null;
  onSelect: (id: number) => void;
  before: Statics;
  after: Statics;
  snapMm: number;
  onSnap: (mm: number) => void;
  canEdit: boolean;
  /** Dónde poner la pieza para nivelar el ROV (lib/statics.levelWith con lo ya movido). */
  levelPlan: (id: number, axes: LevelAxes, maxM: number) => LevelPlan | LevelFailure;
  /** Las piezas con las que se nivela moviéndolas menos. */
  levelRanking: (axes: LevelAxes) => { id: number; delta: Vec; distanceM: number }[];
}) {
  const { config, before: b, after: a } = props;
  const [saving, setSaving] = useState(false);
  const byId = new Map(config.components.map((c) => [c.id, c]));
  const selected = props.selectedId !== null ? byId.get(props.selectedId) : undefined;
  const shift = (props.selectedId !== null && props.shifts.get(props.selectedId)) || ([0, 0, 0] as Vec);
  const moved = [...props.shifts.entries()];

  const deg = (s: Statics, key: "bowUpDeg" | "heelStarboardDeg") =>
    s.attitude ? `${fmt(s.attitude[key], 1, { sign: true })}°` : "sin equilibrio";
  const mm = (v: number) => fmt(v * 1000, 1);

  return (
    <Stack gap="xs" className="move-panel">
      <Group justify="space-between" align="flex-end" gap="xs">
        <Text size="xs" c="dimmed" maw={620}>
          Haz clic en una pieza y arrastra sus flechas: <b style={{ color: "#e03131" }}>roja</b> hacia proa,{" "}
          <b style={{ color: "#2f9e44" }}>verde</b> hacia babor y <b style={{ color: "#1971c2" }}>azul</b> hacia arriba.
          Al soltar, el ROV se inclina hasta su nuevo equilibrio. Mover piezas no cambia la flotabilidad neta: solo el
          CG y el CB.
        </Text>
        <Group gap={6}>
          <Text size="xs" c="dimmed">
            Paso
          </Text>
          <SegmentedControl
            size="xs"
            value={String(props.snapMm)}
            onChange={(v) => props.onSnap(Number(v))}
            data={["1", "5", "10"].map((v) => ({ value: v, label: `${v} mm` }))}
          />
        </Group>
      </Group>

      <SimpleGrid cols={{ base: 1, md: 2 }} spacing="sm">
        <Stack gap={6}>
          {selected ? (
            selected.installed ? (
              <>
                <Group justify="space-between" gap="xs">
                  <Text size="sm" fw={600}>
                    {selected.name}
                  </Text>
                  <Button
                    size="compact-xs"
                    variant="subtle"
                    leftSection={<IconArrowBackUp size={12} />}
                    disabled={!props.shifts.has(selected.id)}
                    onClick={() => props.onShift(selected.id, null)}
                  >
                    A su sitio
                  </Button>
                </Group>
                <SimpleGrid cols={3} spacing={6}>
                  {AXES.map((label, i) => (
                    <NumberInput
                      key={label}
                      size="xs"
                      label={`Mover ${label} [mm]`}
                      value={Math.round(shift[i]! * 10000) / 10}
                      step={props.snapMm}
                      decimalScale={1}
                      decimalSeparator=","
                      allowNegative
                      onChange={(v) => {
                        if (typeof v !== "number") return;
                        const next = [...shift] as Vec;
                        next[i] = v / 1000;
                        props.onShift(selected.id, next);
                      }}
                    />
                  ))}
                </SimpleGrid>
                <Text size="xs" c="dimmed">
                  CG ahora en ({selected.cg_m.map((v, i) => fmt((v + shift[i]!) * 1000, 0)).join(", ")}) mm.
                </Text>
              </>
            ) : (
              <Text size="sm" c="dimmed">
                «{selected.name}» no está instalado: no cuenta en el equilibrio.
              </Text>
            )
          ) : (
            <Text size="sm" c="dimmed">
              Ninguna pieza seleccionada.
            </Text>
          )}
          <LevelBox
            selectedId={selected?.installed ? selected.id : null}
            names={new Map(config.components.map((c) => [c.id, c.name]))}
            onShift={props.onShift}
            onSelect={props.onSelect}
            levelPlan={props.levelPlan}
            levelRanking={props.levelRanking}
          />
          {moved.length > 0 && (
            <Table fz="xs" verticalSpacing={2} withRowBorders={false}>
              <Table.Tbody>
                {moved.map(([id, v]) => (
                  <Table.Tr key={id} bg={id === props.selectedId ? "orange.0" : undefined}>
                    <Table.Td>
                      <UnstyledButton fz="xs" onClick={() => props.onSelect(id)}>
                        {byId.get(id)?.name ?? `#${id}`}
                      </UnstyledButton>
                    </Table.Td>
                    <Table.Td ta="right" className="num">
                      {shiftText(v)}
                    </Table.Td>
                    <Table.Td w={28}>
                      <Tooltip label="Volver a su sitio">
                        <ActionIcon size="xs" variant="subtle" color="gray" onClick={() => props.onShift(id, null)}>
                          <IconArrowBackUp size={12} />
                        </ActionIcon>
                      </Tooltip>
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          )}
        </Stack>

        <Stack gap={6}>
          <Table fz="xs" verticalSpacing={2} withRowBorders={false}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th />
                <Table.Th ta="right">Ahora</Table.Th>
                <Table.Th ta="right">Con las piezas movidas</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              <Row label="Proa arriba" before={deg(b, "bowUpDeg")} after={deg(a, "bowUpDeg")} />
              <Row label="Escora a estribor" before={deg(b, "heelStarboardDeg")} after={deg(a, "heelStarboardDeg")} />
              <Row label="BG [mm]" before={mm(b.bgM)} after={mm(a.bgM)} />
              {AXES.map((label, i) => (
                <Row key={label} label={`CG ${label} [mm]`} before={mm(b.cg[i]!)} after={mm(a.cg[i]!)} />
              ))}
              <Row
                label="Rigidez [N·m/rad]"
                before={fmt(b.stiffnessNmPerRad, 2)}
                after={fmt(a.stiffnessNmPerRad, 2)}
              />
            </Table.Tbody>
          </Table>
          {a.attitude && Math.abs(a.attitude.bowUpDeg) < 1 && Math.abs(a.attitude.heelStarboardDeg) < 1 && (
            <Text size="xs" c="teal.8" fw={600}>
              Nivelado (menos de 1° de cabeceo y de escora).
            </Text>
          )}
          {!a.attitude && (
            <Text size="xs" c="red" fw={600}>
              El CB queda por debajo del CG: el ROV volcaría.
            </Text>
          )}
          <Group gap="xs">
            <Tooltip label="Con el rol de solo consulta no se pueden guardar escenarios" disabled={props.canEdit}>
              <Button
                size="xs"
                leftSection={<IconDeviceFloppy size={14} />}
                disabled={!props.canEdit || moved.length === 0}
                onClick={() => setSaving(true)}
              >
                Guardar como escenario
              </Button>
            </Tooltip>
            <Button size="xs" variant="default" disabled={moved.length === 0} onClick={props.onReset}>
              Deshacer todo
            </Button>
          </Group>
          <Text size="xs" c="dimmed">
            Se calcula en el navegador con las mismas fórmulas que el motor. Al guardar, el servidor lo recalcula todo,
            también la flotación en superficie con las formas.
          </Text>
        </Stack>
      </SimpleGrid>
      <SaveScenarioModal
        opened={saving}
        config={config}
        shifts={props.shifts}
        onClose={() => setSaving(false)}
        onSaved={props.onReset}
      />
    </Stack>
  );
}

const AXES_LABEL: Record<LevelAxes, string> = {
  both: "Cabeceo y escora",
  pitch: "Solo cabeceo",
  heel: "Solo escora",
};

const FAILURE: Record<LevelFailure, string> = {
  "no-piece": "Esta pieza no está instalada: no cuenta en el equilibrio.",
  unstable: "El CB está por debajo del CG: el ROV volcaría, y mover piezas en horizontal no lo arregla. Hay que bajar peso o subir flotación.",
  neutral: "Esta pieza pesa lo mismo que el agua que desplaza, en proporción al conjunto: moverla no inclina el ROV.",
};

/** «Nivelar con esta pieza» y la lista de las piezas que hay que mover menos. */
function LevelBox(props: {
  selectedId: number | null;
  names: Map<number, string>;
  onShift: (id: number, v: Vec | null) => void;
  onSelect: (id: number) => void;
  levelPlan: (id: number, axes: LevelAxes, maxM: number) => LevelPlan | LevelFailure;
  levelRanking: (axes: LevelAxes) => { id: number; delta: Vec; distanceM: number }[];
}) {
  const [axes, setAxes] = useLocalStorage<LevelAxes>({ key: "rovlab.levelAxes", defaultValue: "both" });
  const [maxMm, setMaxMm] = useLocalStorage<number>({ key: "rovlab.levelMaxMm", defaultValue: 100 });
  const [outcome, setOutcome] = useState<LevelPlan | LevelFailure | null>(null);
  const [showRanking, setShowRanking] = useState(false);
  useEffect(() => setOutcome(null), [props.selectedId, axes, maxMm]);
  const ranking = showRanking ? props.levelRanking(axes).slice(0, 6) : [];
  // Ya nivelado (menos de 0,05 mm que mover): la lista no dice nada útil.
  const level = ranking.length > 0 && ranking[0]!.distanceM < 5e-5;
  const deg = (v: number) => `${fmt(v, 1, { sign: true })}°`;

  return (
    <Paper withBorder p="xs" radius="sm" className="level-box">
      <Stack gap={6}>
        <Group gap={6} justify="space-between" wrap="wrap">
          <Text size="sm" fw={600}>
            Nivelar con una pieza
          </Text>
          <SegmentedControl
            size="xs"
            value={axes}
            onChange={(v) => setAxes(v as LevelAxes)}
            data={(Object.keys(AXES_LABEL) as LevelAxes[]).map((v) => ({ value: v, label: AXES_LABEL[v] }))}
          />
        </Group>
        <Group gap="xs" align="flex-end">
          <NumberInput
            size="xs"
            w={150}
            label="Como mucho [mm]"
            description="desde su sitio, por eje"
            min={1}
            max={2000}
            value={maxMm}
            onChange={(v) => typeof v === "number" && v > 0 && setMaxMm(v)}
            allowNegative={false}
            decimalScale={0}
          />
          <Tooltip label="Elige antes un componente instalado" disabled={props.selectedId !== null}>
            <Button
              size="xs"
              variant="light"
              leftSection={<IconScale size={14} />}
              disabled={props.selectedId === null}
              onClick={() => {
                if (props.selectedId === null) return;
                const plan = props.levelPlan(props.selectedId, axes, maxMm / 1000);
                setOutcome(plan);
                if (typeof plan !== "string") props.onShift(plan.id, plan.shift);
              }}
            >
              Nivelar con esta pieza
            </Button>
          </Tooltip>
        </Group>
        {outcome !== null && typeof outcome === "string" && (
          <Alert color="orange" p="xs">
            <Text size="xs">{FAILURE[outcome]}</Text>
          </Alert>
        )}
        {outcome !== null && typeof outcome !== "string" && (
          <Alert color={outcome.limited ? "orange" : "teal"} p="xs">
            <Text size="xs">
              {outcome.limited ? (
                <>
                  Con ±{fmt(maxMm, 0)} mm no llega: haría falta {shiftText(outcome.needed, 1)} desde su sitio. Se queda en{" "}
                  {shiftText(outcome.shift, 1)}
                </>
              ) : outcome.delta.every((x, i) => Math.abs(x - outcome.shift[i]!) < 1e-9) ? (
                <>Movida {shiftText(outcome.shift, 1)} desde su sitio</>
              ) : (
                <>
                  Movida {shiftText(outcome.delta, 1)} desde donde estaba; en total, {shiftText(outcome.shift, 1)} desde su
                  sitio
                </>
              )}
              {outcome.after.attitude &&
                `: ${deg(outcome.after.attitude.bowUpDeg)} de proa y ${deg(outcome.after.attitude.heelStarboardDeg)} de escora.`}
            </Text>
          </Alert>
        )}
        <UnstyledButton fz="xs" c="blue" onClick={() => setShowRanking(!showRanking)}>
          {showRanking ? "Ocultar" : "¿Con qué pieza hay que mover menos?"}
        </UnstyledButton>
        {showRanking &&
          (ranking.length === 0 ? (
            <Text size="xs" c="dimmed">
              Sin equilibrio estable no se puede nivelar moviendo piezas.
            </Text>
          ) : level ? (
            <Text size="xs" c="teal.8">
              Ya está nivelado{axes === "pitch" ? " de cabeceo" : axes === "heel" ? " de escora" : ""}: no hace falta
              mover nada más.
            </Text>
          ) : (
            <Table fz="xs" verticalSpacing={2} withRowBorders={false} className="level-ranking">
              <Table.Tbody>
                {ranking.map((r) => {
                  const over = Math.max(Math.abs(r.delta[0]), Math.abs(r.delta[1])) * 1000 > maxMm;
                  return (
                    <Table.Tr key={r.id} bg={r.id === props.selectedId ? "orange.0" : undefined}>
                      <Table.Td>
                        <UnstyledButton fz="xs" onClick={() => props.onSelect(r.id)}>
                          {props.names.get(r.id) ?? `#${r.id}`}
                        </UnstyledButton>
                      </Table.Td>
                      <Table.Td ta="right" className="num" c={over ? "orange.8" : undefined}>
                        {shiftText(r.delta)}
                      </Table.Td>
                    </Table.Tr>
                  );
                })}
              </Table.Tbody>
            </Table>
          ))}
        {showRanking && ranking.length > 0 && !level && (
          <Text size="xs" c="dimmed">
            Cuánto habría que mover cada una desde donde está ahora; en naranja, las que pasan del límite. Un clic la
            elige.
          </Text>
        )}
      </Stack>
    </Paper>
  );
}

function SaveScenarioModal(props: {
  opened: boolean;
  config: Configuration;
  shifts: Map<number, Vec>;
  onClose: () => void;
  onSaved: () => void;
}) {
  const navigate = useNavigate();
  const names = new Map(props.config.components.map((c) => [c.id, c.name]));
  const lines = [...props.shifts.entries()].map(([id, v]) => `- ${names.get(id) ?? id}: ${shiftText(v)}`);
  const defaultName = `${props.config.name} · piezas movidas`.slice(0, 200);
  const [name, setName] = useState("");
  const [notes, setNotes] = useState("");
  const save = useMutation({
    mutationFn: () =>
      api.createScenario(props.config.id, {
        name: name.trim() || defaultName,
        notes: notes.trim() || `Piezas movidas en el visor 3D sobre «${props.config.name}»:\n${lines.join("\n")}`,
        additions: [],
        moves: [...props.shifts.entries()].map(([component_id, shift_m]) => ({ component_id, shift_m })),
        origin: "3d",
      }),
    onSuccess: (child) => {
      props.onSaved();
      props.onClose();
      notifyOk(`Escenario «${child.name}» creado.`);
      navigate(`/configurations/${child.id}`);
    },
    onError: (e) => notifyError(e),
  });
  return (
    <Modal opened={props.opened} onClose={props.onClose} title="Guardar como escenario">
      <Stack gap="sm">
        <Text size="sm">
          Se crea un borrador derivado de «{props.config.name}» con {lines.length} pieza{lines.length === 1 ? "" : "s"}{" "}
          movida{lines.length === 1 ? "" : "s"}; «{props.config.name}» no cambia.
        </Text>
        <Text size="xs" c="dimmed" style={{ whiteSpace: "pre-wrap" }}>
          {lines.join("\n")}
        </Text>
        <TextInput label="Nombre" placeholder={defaultName} value={name} onChange={(e) => setName(e.currentTarget.value)} />
        <Textarea
          label="Notas"
          placeholder="Por defecto, la lista de piezas movidas"
          autosize
          minRows={2}
          value={notes}
          onChange={(e) => setNotes(e.currentTarget.value)}
        />
        <Group justify="flex-end">
          <Button variant="default" onClick={props.onClose}>
            Cancelar
          </Button>
          <Button loading={save.isPending} onClick={() => save.mutate()}>
            Crear escenario
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
