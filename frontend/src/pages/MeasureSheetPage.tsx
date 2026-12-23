// Hoja para imprimir (incremento 12): el plan de medidas con huecos para apuntar a mano, las
// comprobaciones del ROV entero con los valores que espera el modelo y las preguntas abiertas
// para el técnico. Pensada para llevarla al taller en papel.
import { Alert, Anchor, Breadcrumbs, Button, Group, Loader, Stack, Table, Text, Title } from "@mantine/core";
import { IconPrinter } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router";

import { api, type Band } from "../api/client";
import { WaterBar } from "../components/WaterBar";
import { fmt } from "../lib/units";
import { useWater, waterName } from "../lib/water";
import { VARIABLE_VERB } from "../lib/workshop";

const SHEET_STEPS = 20;
const BLANK_ROWS = 4;

const pm = (b: Band | null | undefined, decimals: number) =>
  b ? `${fmt(b.nominal, decimals, { sign: true })} ± ${fmt(2 * b.sigma, decimals)}` : "—";

function Blank({ width = 110 }: { width?: number }) {
  return <div className="sheet-blank" style={{ minWidth: width }} />;
}

export function MeasureSheetPage() {
  const configId = Number(useParams().configId);
  const [water, setWater] = useWater();
  const config = useQuery({ queryKey: ["configuration", configId], queryFn: () => api.configuration(configId) });
  const environments = useQuery({ queryKey: ["environments"], queryFn: api.environments });
  const ready = water !== null && (config.data?.components.length ?? 0) > 0;
  const hash = config.data?.content_hash ?? null;
  const plan = useQuery({
    queryKey: ["measurement-plan", configId, water, 0, hash, SHEET_STEPS],
    queryFn: () => api.measurementPlan(configId, water!, 0, SHEET_STEPS),
    enabled: ready,
    retry: false,
  });
  const result = useQuery({
    queryKey: ["result", configId, water, null, 0, hash],
    queryFn: () => api.result(configId, water!, null, 0),
    enabled: ready,
    retry: false,
  });
  const questions = useQuery({ queryKey: ["questions"], queryFn: api.questions });

  if (config.isLoading) return <Loader />;
  if (!config.data) return <Alert color="red">No se ha podido cargar la configuración.</Alert>;
  const data = config.data;
  const open = (questions.data ?? []).filter(
    (q) => q.status === "open" && (q.rov_id === null || q.rov_id === data.rov_id),
  );
  const r = result.data;

  return (
    <Stack gap="sm" maw={1000} mx="auto" className="report-page measure-sheet">
      <Breadcrumbs className="no-print">
        <Anchor component={Link} to="/">
          ROV
        </Anchor>
        <Anchor component={Link} to={`/rovs/${data.rov_id}`}>
          {data.rov_code}
        </Anchor>
        <Anchor component={Link} to={`/configurations/${data.id}`}>
          {data.name}
        </Anchor>
        <Anchor component={Link} to={`/configurations/${data.id}/medir`}>
          Medir en taller
        </Anchor>
        <Text>Hoja para imprimir</Text>
      </Breadcrumbs>
      <Group justify="space-between" className="no-print">
        <WaterBar environments={environments.data ?? []} water={water} onWater={setWater} />
        <Button size="xs" leftSection={<IconPrinter size={14} />} onClick={() => window.print()} disabled={!plan.data}>
          Imprimir
        </Button>
      </Group>
      {water === null && <Alert color="orange">Elige el agua para preparar la hoja.</Alert>}

      <div>
        <Title order={3}>
          Hoja de medidas · {data.rov_code} · {data.name}
        </Title>
        <Text size="sm" c="dimmed">
          Preparada el {new Date().toLocaleDateString("es-ES")} con {water ? waterName(water, environments.data ?? []) : "—"}.
        </Text>
        <Text size="sm" mt={6}>
          Medido por: <span className="sheet-inline-blank" /> Fecha: <span className="sheet-inline-blank" /> Báscula:{" "}
          <span className="sheet-inline-blank" />
        </Text>
      </div>

      {plan.data && (
        <Text size="sm">
          Ahora la flotabilidad neta es <b>{pm(plan.data.net_buoyancy_kg, 3)} kg</b> y el cabeceo{" "}
          <b>{pm(plan.data.bow_up_deg, 1)}°</b> (± a 2σ). El {fmt(100 * plan.data.estimated_mass_fraction, 0)} % de la
          masa es estimada. Mide en este orden: cada fila es lo que más reduce la incertidumbre de lo que queda.
        </Text>
      )}

      <Title order={5}>Cómo medir</Title>
      <Text size="sm" component="div">
        <ul style={{ margin: 0, paddingLeft: 18 }}>
          <li>
            <b>Pesar en aire:</b> tara la báscula, pesa la pieza seca con todo lo que lleva montado (tornillos,
            juntas, cables) dos veces y apunta la media. Si hay varias unidades iguales, pesa una.
          </li>
          <li>
            <b>Volumen por pesada sumergida:</b> cuelga la pieza de la báscula con un hilo fino, sumérgela del todo
            en un cubo sin que toque las paredes y sin burbujas, y apunta lo que marca. Si flota, apunta cuánto hay
            que empujarla hacia abajo como valor negativo (o añade un peso conocido y réstalo). Volumen = (aire −
            sumergido) / densidad del agua.
          </li>
          <li>
            <b>Posición del CG:</b> en milímetros, en los ejes del ROV: X hacia proa, Y hacia babor y Z hacia arriba,
            desde el origen del ROV.
          </li>
        </ul>
      </Text>

      {plan.isLoading && <Loader size="sm" />}
      {plan.data && (
        <Table withTableBorder withColumnBorders fz="sm" verticalSpacing={6}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th w={28}>#</Table.Th>
              <Table.Th>Componente</Table.Th>
              <Table.Th>Qué medir</Table.Th>
              <Table.Th>Ahora</Table.Th>
              <Table.Th w={150}>Medido</Table.Th>
              <Table.Th w={180}>Notas</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {plan.data.steps.map((s, i) => {
              const now =
                s.variable === "mass"
                  ? `${fmt(s.value * 1000, 0)} g`
                  : s.variable === "volume"
                    ? `${fmt(s.value * 1000, 3)} L`
                    : `${s.cg_m.map((v) => fmt(v * 1000, 0)).join(", ")} mm`;
              const unit =
                s.variable === "mass" ? "g" : s.variable === "volume" ? "g aire / g sumergido" : "X, Y, Z mm";
              return (
                <Table.Tr key={`${s.component_id}-${s.variable}`}>
                  <Table.Td>{i + 1}</Table.Td>
                  <Table.Td>
                    {s.name}
                    {s.quantity > 1 && (
                      <Text span size="xs" c="dimmed">
                        {" "}
                        (×{s.quantity}, una unidad)
                      </Text>
                    )}
                  </Table.Td>
                  <Table.Td>
                    {VARIABLE_VERB[s.variable]}
                    <Text size="xs" c="dimmed">
                      queda ± {fmt(2 * s.net_sigma_after_kg, 3)} kg
                    </Text>
                  </Table.Td>
                  <Table.Td>
                    {now}
                    <Text size="xs" c="dimmed">
                      {s.source ?? "sin fuente"}
                    </Text>
                  </Table.Td>
                  <Table.Td>
                    <Text size="xs" c="dimmed" ta="right">
                      {unit}
                    </Text>
                  </Table.Td>
                  <Table.Td />
                </Table.Tr>
              );
            })}
            {Array.from({ length: BLANK_ROWS }, (_, i) => (
              <Table.Tr key={`blank-${i}`}>
                <Table.Td>{plan.data.steps.length + i + 1}</Table.Td>
                <Table.Td h={34} />
                <Table.Td />
                <Table.Td />
                <Table.Td />
                <Table.Td />
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}

      {r && (
        <>
          <Title order={5}>El ROV entero</Title>
          <Text size="sm">Al final, con todo montado como en «{data.name}». Lo esperado es lo que calcula el modelo ahora.</Text>
          <Table withTableBorder withColumnBorders fz="sm" verticalSpacing={6}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Comprobación</Table.Th>
                <Table.Th>Esperado</Table.Th>
                <Table.Th w={180}>Medido</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              <Table.Tr>
                <Table.Td>Peso en aire</Table.Td>
                <Table.Td>{fmt(r.total_mass_kg, 3)} kg</Table.Td>
                <Table.Td />
              </Table.Tr>
              <Table.Tr>
                <Table.Td>
                  Sumergido del todo, colgado de la báscula
                  <Text size="xs" c="dimmed">
                    negativo: empuja hacia arriba
                  </Text>
                </Table.Td>
                <Table.Td>{fmt(-r.net_buoyancy_kg, 3, { sign: true })} kg</Table.Td>
                <Table.Td />
              </Table.Tr>
              {r.attitude && (
                <Table.Tr>
                  <Table.Td>Actitud en reposo, sumergido (IMU o nivel)</Table.Td>
                  <Table.Td>
                    proa {r.attitude.bow_up_deg >= 0 ? "arriba" : "abajo"} {fmt(Math.abs(r.attitude.bow_up_deg), 1)}°, escora
                    a {r.attitude.heel_starboard_deg >= 0 ? "estribor" : "babor"}{" "}
                    {fmt(Math.abs(r.attitude.heel_starboard_deg), 1)}°
                  </Table.Td>
                  <Table.Td />
                </Table.Tr>
              )}
              <Table.Tr>
                <Table.Td>Flotando en superficie: proa, escora y cuánto asoma</Table.Td>
                <Table.Td>
                  <Text size="xs" c="dimmed">
                    ver «Flotando en superficie»
                  </Text>
                </Table.Td>
                <Table.Td />
              </Table.Tr>
            </Table.Tbody>
          </Table>
          <Text size="xs" c="dimmed">
            Después, regístralo como ensayo en la aplicación («Registrar ensayo»): así se comprueba el modelo y se
            corrigen el CG y el volumen.
          </Text>
        </>
      )}

      {open.length > 0 && (
        <div className="print-break">
          <Title order={5} mb={4}>
            Preguntas para el técnico
          </Title>
          <Text size="sm" mb="xs">
            También se pueden contestar en la aplicación, en «Preguntas».
          </Text>
          <Stack gap="sm">
            {open.map((q) => (
              <div key={q.id} className="sheet-question">
                <Text size="sm">
                  <b>
                    {q.code}
                    {q.rov_code ? ` · ${q.rov_code}` : ""}.
                  </b>{" "}
                  {q.text}
                </Text>
                <Blank width={0} />
                <Blank width={0} />
              </div>
            ))}
          </Stack>
        </div>
      )}
    </Stack>
  );
}
