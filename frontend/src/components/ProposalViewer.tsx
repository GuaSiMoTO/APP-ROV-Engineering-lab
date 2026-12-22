// Vista 3D animada de una propuesta del solver: el ROV como está, después aparece el lastre o
// la espuma (y se deslizan las piezas que se mueven), y al final se endereza a su actitud nueva.
import { Button, Group, Modal, SegmentedControl, Stack, Text } from "@mantine/core";
import { IconPlayerPlay } from "@tabler/icons-react";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";

import type { Alternative, Configuration, ResultSummary } from "../api/client";
import { fmt } from "../lib/units";
import { heelText, pitchText } from "./ResultsPanel";
import type { ExtraPiece, Posture } from "./RovViewer3D";
import { modelUrl, RovViewer3D, verticalOf, ViewerBoundary, ViewerLoading, type Vec } from "./viewer3d";

type Stage = "now" | "added" | "settled";

const CAPTION: Record<Stage, string> = {
  now: "Ahora: así se queda sumergido y en reposo.",
  added: "Se añade la propuesta: el CG y el CB se desplazan y aparece un par que lo gira…",
  settled: "…hasta que el CG y el CB vuelven a quedar en la misma vertical: así se queda con la propuesta.",
};

function attitudeText(r: ResultSummary): string {
  const a = r.attitude;
  return a ? `${pitchText(a.bow_up_deg)} · ${heelText(a.heel_starboard_deg)}` : "sin equilibrio estable";
}

export function ProposalViewerModal(props: {
  opened: boolean;
  onClose: () => void;
  config: Configuration;
  base: ResultSummary;
  alternative: Alternative | null;
  index: number;
  gravity: number;
}) {
  const { base, alternative: alt } = props;
  const [stage, setStage] = useState<Stage>("now");
  const timers = useRef<number[]>([]);
  const clear = () => {
    for (const t of timers.current) window.clearTimeout(t);
    timers.current = [];
  };
  const goProposal = (delay = 0) => {
    clear();
    timers.current.push(window.setTimeout(() => setStage("added"), delay));
    timers.current.push(window.setTimeout(() => setStage("settled"), delay + 1300));
  };
  const play = () => {
    clear();
    setStage("now");
    goProposal(1100);
  };
  // Al abrir, se reproduce una vez.
  useEffect(() => {
    if (props.opened) play();
    else clear();
    return clear;
  }, [props.opened, props.index]);

  const extras = useMemo<ExtraPiece[]>(
    () =>
      (alt?.additions ?? []).map((a, i) => ({
        key: `${i}-${a.point.name}`,
        position: a.point.position_m as Vec,
        volumeM3: a.volume_m3,
        kind: a.point.kind === "foam" ? "foam" : "ballast",
        label:
          a.point.kind === "foam"
            ? `+${fmt(a.volume_m3 * 1000, 2)} L espuma`
            : `+${fmt(a.mass_kg * 1000, 0)} g plomo`,
      })),
    [alt],
  );
  const offsets = useMemo(
    () => new Map((alt?.moves ?? []).map((m) => [m.component_id, m.shift_m as Vec])),
    [alt],
  );
  if (!alt) return null;

  const withProposal = stage !== "now";
  const centres = withProposal ? alt.result : base;
  const tilt = stage === "settled" ? alt.result : base;
  const vertical = tilt.attitude ? verticalOf(tilt.attitude.bow_up_deg, tilt.attitude.heel_starboard_deg) : null;
  const posture: Posture = vertical ? "rest" : "level";
  const g = props.gravity;
  const forces = {
    buoyancyN: (centres.total_mass_kg + centres.net_buoyancy_kg) * g,
    weightN: centres.total_mass_kg * g,
    floatingCb: null,
  };
  const url = modelUrl(props.config);

  return (
    <Modal opened={props.opened} onClose={props.onClose} title={`Propuesta ${props.index + 1} en 3D`} size="90%">
      <Stack gap="xs">
        <Group justify="space-between">
          <SegmentedControl
            size="xs"
            value={withProposal ? "proposal" : "now"}
            onChange={(v) => {
              clear();
              if (v === "now") setStage("now");
              else goProposal();
            }}
            data={[
              { value: "now", label: "Ahora" },
              { value: "proposal", label: "Con la propuesta" },
            ]}
          />
          <Button size="xs" variant="light" leftSection={<IconPlayerPlay size={14} />} onClick={play}>
            Reproducir
          </Button>
        </Group>
        <div style={{ position: "relative" }}>
          <ViewerBoundary resetKey={url}>
            <Suspense fallback={<ViewerLoading height={520} />}>
              <RovViewer3D
                height={520}
                url={url}
                posture={posture}
                colorMode="type"
                vertical={vertical}
                waterOffset={null}
                cg={centres.cg_m as Vec}
                cb={centres.cb_m as Vec}
                effect={new Map()}
                forces={forces}
                extras={withProposal ? extras : []}
                offsets={withProposal ? offsets : new Map()}
                ghost
                selectedId={null}
                hoveredId={null}
                onSelect={() => undefined}
                onHover={() => undefined}
              />
            </Suspense>
          </ViewerBoundary>
          <Text
            size="sm"
            fw={600}
            style={{
              position: "absolute",
              bottom: 8,
              left: 10,
              background: "rgba(255,255,255,0.88)",
              padding: "2px 8px",
              borderRadius: 4,
              pointerEvents: "none",
            }}
          >
            {CAPTION[stage]}
          </Text>
        </div>
        <Group gap="xl">
          <Text size="sm" className="num">
            <b>Ahora:</b> {fmt(base.net_buoyancy_kg, 3, { sign: true })} kg · {attitudeText(base)}
          </Text>
          <Text size="sm" className="num">
            <b>Con la propuesta:</b> {fmt(alt.result.net_buoyancy_kg, 3, { sign: true })} kg ·{" "}
            {attitudeText(alt.result)}
          </Text>
        </Group>
        <Text size="xs" c="dimmed">
          El casco se ve translúcido para que se vea lo que se añade: los cubos oscuros son el
          plomo y los amarillos la espuma, del tamaño de su volumen (los muy pequeños se agrandan
          para que se vean). Flechas: empuje en el CB y peso en el CG.
        </Text>
      </Stack>
    </Modal>
  );
}
