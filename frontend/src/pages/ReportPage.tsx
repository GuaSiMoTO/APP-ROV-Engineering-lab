// Informe imprimible. Se dibuja solo con lo que el informe guardó (entradas y resultados),
// así que muestra siempre lo mismo; «Comprobar» lo recalcula con el motor actual.
import {
  Alert,
  Anchor,
  Badge,
  Breadcrumbs,
  Button,
  Card,
  Grid,
  Group,
  List,
  Loader,
  SimpleGrid,
  Stack,
  Table,
  Text,
  Title,
} from "@mantine/core";
import { IconCheck, IconPrinter, IconRefresh, IconTrash, IconX } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";
import { Link, useNavigate, useParams } from "react-router";

import {
  api,
  type Component,
  type Contribution,
  type Report,
  type ReportContent,
  type ReportKind,
  type ReportVerification,
} from "../api/client";
import { ResultsPanel } from "../components/ResultsPanel";
import { RovViews } from "../components/RovViews";
import { SurfaceSummary } from "../components/SurfaceCard";
import { UncertaintyCard } from "../components/UncertaintyCard";
import { useAuth } from "../lib/auth";
import { SOURCE_LABEL, TYPE_LABEL } from "../lib/labels";
import { notifyError } from "../lib/notify";
import { fmt, fmtQ } from "../lib/units";
import { ComparisonView } from "./ComparePage";
import {
  ComparisonTable,
  KINDS,
  VARIABLE_LABEL,
  ValidationBadge,
  adjustmentValue,
  summaryOf,
} from "./TestSessionPage";

type ConfigurationSection = NonNullable<ReportContent["configuration"]>;
type TestSessionSection = NonNullable<ReportContent["test_session"]>;
type ComparisonSection = NonNullable<ReportContent["comparison"]>;

export const KIND_LABEL: Record<ReportKind, string> = {
  configuration: "Informe de configuración",
  test_session: "Informe de ensayo",
  comparison: "Informe de comparación",
};

const dateFmt = new Intl.DateTimeFormat("es-ES", { dateStyle: "long", timeStyle: "short" });
const noop = () => undefined;

export function ReportPage() {
  const reportId = Number(useParams().reportId);
  const { isAdmin } = useAuth();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const report = useQuery({ queryKey: ["report", reportId], queryFn: () => api.report(reportId) });
  const verify = useMutation({ mutationFn: () => api.verifyReport(reportId), onError: (e) => notifyError(e) });
  const remove = useMutation({
    mutationFn: () => api.deleteReport(reportId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["rov-reports"] });
      navigate(`/rovs/${report.data!.rov_id}`);
    },
    onError: (e) => notifyError(e),
  });

  if (report.isLoading) return <Loader />;
  if (report.error) return <Alert color="red">{report.error.message}</Alert>;
  const r = report.data!;
  const c = r.content;

  return (
    <Stack gap="sm" maw={1200} mx="auto" className="report-page">
      <Group justify="space-between" className="no-print">
        <Breadcrumbs>
          <Anchor component={Link} to="/">
            ROV
          </Anchor>
          <Anchor component={Link} to={`/rovs/${r.rov_id}`}>
            {c.rov.code}
          </Anchor>
          <Text>Informe {r.id}</Text>
        </Breadcrumbs>
        <Group gap="xs">
          <Button size="xs" leftSection={<IconPrinter size={14} />} onClick={() => window.print()}>
            Imprimir o guardar PDF
          </Button>
          <Button
            size="xs"
            variant="default"
            leftSection={<IconRefresh size={14} />}
            loading={verify.isPending}
            onClick={() => verify.mutate()}
          >
            Comprobar que se reproduce
          </Button>
          {isAdmin && (
            <Button
              size="xs"
              variant="subtle"
              color="red"
              leftSection={<IconTrash size={14} />}
              onClick={() => {
                if (window.confirm(`¿Borrar el informe «${r.title}»? No se puede deshacer.`)) remove.mutate();
              }}
            >
              Borrar
            </Button>
          )}
        </Group>
      </Group>

      {verify.data && <VerificationAlert v={verify.data} />}

      <ReportHeader report={r} />

      {c.configuration && <ConfigurationView section={c.configuration} />}
      {c.test_session && <TestSessionView section={c.test_session} reportId={r.id} />}
      {c.comparison && <ComparisonSectionView section={c.comparison} />}

      <Card withBorder p="sm">
        <Title order={5}>Hipótesis del cálculo</Title>
        <List size="sm" spacing={2} mt={4}>
          {c.hypotheses.map((h) => (
            <List.Item key={h}>{h}</List.Item>
          ))}
        </List>
      </Card>
      <Text size="xs" c="dimmed">
        Generado con ROV Engineering Lab, motor {r.engine_version}. El informe guarda todas sus
        entradas: con «Comprobar» se recalcula a partir de ellas. Huella del contenido (SHA-256):{" "}
        <span className="num">{r.content_sha256}</span>.
      </Text>
    </Stack>
  );
}

function VerificationAlert({ v }: { v: ReportVerification }) {
  const ok = v.identical && v.content_intact;
  return (
    <Alert
      color={ok ? "green" : "red"}
      icon={ok ? <IconCheck size={16} /> : <IconX size={16} />}
      title={
        ok
          ? `Comprobado el ${dateFmt.format(new Date())}: recalculado con el motor ${v.engine_version_now}, da exactamente los mismos números.`
          : "El informe no se reproduce igual"
      }
    >
      <Stack gap={2}>
        {!v.content_intact && (
          <Text size="sm">El contenido guardado ha cambiado desde que se generó (la huella no coincide).</Text>
        )}
        {v.engine_version_now !== v.engine_version_stored && (
          <Text size="sm">
            Se generó con el motor {v.engine_version_stored}; ahora es el {v.engine_version_now}.
          </Text>
        )}
        {!v.identical && (
          <>
            <Text size="sm">{v.difference_count} valores distintos al recalcular, por ejemplo:</Text>
            <List size="xs">
              {v.differences.map((d) => (
                <List.Item key={d.path}>
                  <span className="num">
                    {d.path}: {String(d.stored)} → {String(d.recomputed)}
                  </span>
                </List.Item>
              ))}
            </List>
          </>
        )}
        {v.sources.map((s) => (
          <Text key={s} size="xs" c="dimmed">
            {s}
          </Text>
        ))}
      </Stack>
    </Alert>
  );
}

function ReportHeader({ report: r }: { report: Report }) {
  const c = r.content;
  const hash =
    c.configuration?.result?.input_hash ?? c.test_session?.model.result?.input_hash ?? null;
  return (
    <Card withBorder p="sm">
      <Text size="xs" c="dimmed" tt="uppercase" fw={600}>
        {KIND_LABEL[c.kind]} · nº {r.id}
      </Text>
      <Title order={2}>{c.title}</Title>
      <Text size="sm">
        {c.rov.code} · {c.rov.name}
        {c.rov.rov_type && ` (${c.rov.rov_type})`}
      </Text>
      {c.notes && (
        <Text size="sm" mt={4} style={{ whiteSpace: "pre-wrap" }}>
          {c.notes}
        </Text>
      )}
      <table className="report-meta" style={{ marginTop: 8, fontSize: 12 }}>
        <tbody>
          <tr>
            <td>Generado</td>
            <td>
              {dateFmt.format(new Date(c.generated_at))} por {c.generated_by}
            </td>
          </tr>
          <tr>
            <td>Motor de cálculo</td>
            <td>{c.engine_version}</td>
          </tr>
          {hash && (
            <tr>
              <td>Huella de las entradas</td>
              <td className="num">{hash}</td>
            </tr>
          )}
          {c.rov.frame_origin_description && (
            <tr>
              <td>Origen de coordenadas</td>
              <td>{c.rov.frame_origin_description} · ejes X proa, Y babor, Z arriba</td>
            </tr>
          )}
        </tbody>
      </table>
    </Card>
  );
}

// --- configuración ----------------------------------------------------------------------------

function contributionsOf(section: ConfigurationSection): Map<number, Contribution> {
  const map = new Map<number, Contribution>();
  for (const x of section.result?.contributions ?? []) {
    if (x.component_id !== null && x.component_id !== undefined) map.set(x.component_id, x);
  }
  return map;
}

function ConfigurationHeading({ section, title }: { section: ConfigurationSection; title: string }) {
  const cfg = section.configuration;
  return (
    <div>
      <Title order={4}>{title}</Title>
      <Text size="sm">
        «{cfg.name}» · {cfg.components.length} componentes ·{" "}
        {cfg.status === "frozen" ? "congelada" : "borrador"}
        {cfg.content_hash && (
          <Text span size="xs" c="dimmed">
            {" "}
            · huella {cfg.content_hash.slice(0, 16)}
          </Text>
        )}
      </Text>
      <Text size="sm" c="dimmed">
        Agua: {section.environment.name}, ρ = {fmt(section.environment.water_density_kg_m3, 1)} kg/m³
        {(section.depth_m ?? 0) > 0 && ` · a ${fmt(section.depth_m ?? 0, 0)} m de profundidad`}
        {section.bg_min_m !== null && section.bg_min_m !== undefined &&
          ` · BG mínimo exigido ${fmt(section.bg_min_m * 1000, 0)} mm`}
        {" · "}Monte Carlo: {section.samples.toLocaleString("es-ES")} muestras, semilla {section.seed}
      </Text>
    </div>
  );
}

function ConfigurationView({ section }: { section: ConfigurationSection }) {
  const contributions = useMemo(() => contributionsOf(section), [section]);
  const cfg = section.configuration;
  return (
    <Stack gap="sm">
      <ConfigurationHeading section={section} title="Configuración" />
      {section.error && <Alert color="red">{section.error}</Alert>}
      {section.result && (
        <>
          <RovViews
            components={cfg.components}
            contributions={contributions}
            result={section.result}
            selectedId={null}
            onSelect={noop}
          />
          <Grid gap="sm">
            <Grid.Col span={{ base: 12, xs: 6 }}>
              <ResultsPanel result={section.result} uncertainty={section.uncertainty ?? null} />
            </Grid.Col>
            <Grid.Col span={{ base: 12, xs: 6 }}>
              {section.uncertainty && (
                <UncertaintyCard uncertainty={section.uncertainty} selectedId={null} onSelect={noop} />
              )}
            </Grid.Col>
          </Grid>
        </>
      )}
      {section.surface_requested && (
        <Card withBorder p="sm">
          <Text size="xs" c="dimmed" tt="uppercase" fw={600} mb={6}>
            Flotando en superficie
          </Text>
          {section.surface_error && <Alert color="red">{section.surface_error}</Alert>}
          {section.surface && (
            <SurfaceSummary
              surface={section.surface}
              submergedAttitude={section.result?.attitude ?? null}
            />
          )}
        </Card>
      )}
      <ComponentsTable components={cfg.components} />
      {cfg.external_loads.length > 0 && <LoadsTable section={section} />}
      {cfg.notes && (
        <Card withBorder p="sm">
          <Title order={6}>Notas de la configuración</Title>
          <Text size="sm" style={{ whiteSpace: "pre-wrap" }}>
            {cfg.notes}
          </Text>
        </Card>
      )}
    </Stack>
  );
}

function sigma(value: number | null | undefined, scale: number, decimals: number): string {
  return value === null || value === undefined ? "" : ` ± ${fmt(value * scale, decimals)}`;
}

function vec(v: readonly number[] | null | undefined): string {
  return v ? v.map((x) => fmt(x * 1000, 1)).join(" · ") : "= CG";
}

export function ComponentsTable({ components }: { components: Component[] }) {
  return (
    <Card withBorder p={0}>
      <Title order={5} p="sm" pb={4}>
        Componentes (entradas del cálculo)
      </Title>
      <Table verticalSpacing={2} horizontalSpacing={6} className="num" striped fz="xs">
        <Table.Thead>
          <Table.Tr>
            <Table.Th>Componente</Table.Th>
            <Table.Th>Grupo</Table.Th>
            <Table.Th>Tipo</Table.Th>
            <Table.Th ta="right">Cant.</Table.Th>
            <Table.Th ta="right">Masa [kg]</Table.Th>
            <Table.Th>Fuente</Table.Th>
            <Table.Th ta="right">Volumen [L]</Table.Th>
            <Table.Th>Fuente</Table.Th>
            <Table.Th ta="right">CG x · y · z [mm]</Table.Th>
            <Table.Th ta="right">CB x · y · z [mm]</Table.Th>
            <Table.Th>Posición</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {components.map((c) => (
            <Table.Tr key={c.id} style={c.installed ? undefined : { opacity: 0.5 }}>
              <Table.Td>
                {c.name}
                {!c.installed && " (no instalado)"}
                {c.notes && (
                  <Text size="xs" c="dimmed" lineClamp={2}>
                    {c.notes}
                  </Text>
                )}
              </Table.Td>
              <Table.Td>{c.group}</Table.Td>
              <Table.Td>{TYPE_LABEL[c.displacement_type]}</Table.Td>
              <Table.Td ta="right">{c.quantity}</Table.Td>
              <Table.Td ta="right">
                {fmtQ(c.mass_kg, "mass", 3)}
                {sigma(c.mass_sigma_kg, 1, 3)}
              </Table.Td>
              <Table.Td>{SOURCE_LABEL[c.mass_source]}</Table.Td>
              <Table.Td ta="right">
                {fmtQ(c.volume_m3, "volume", 3)}
                {sigma(c.volume_sigma_m3, 1000, 3)}
              </Table.Td>
              <Table.Td>{SOURCE_LABEL[c.volume_source]}</Table.Td>
              <Table.Td ta="right">{vec(c.cg_m)}</Table.Td>
              <Table.Td ta="right">{vec(c.cb_m)}</Table.Td>
              <Table.Td>
                {c.position_source ? SOURCE_LABEL[c.position_source] : ""}
                {sigma(c.position_sigma_m, 1000, 1)}
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
      <Text size="xs" c="dimmed" px="sm" py={4}>
        Masa y volumen por unidad; ± es la σ propia del dato. Si no tiene, el Monte Carlo usa la de
        su fuente (tabla «σ usadas» del cálculo de incertidumbre).
      </Text>
    </Card>
  );
}

function LoadsTable({ section }: { section: ConfigurationSection }) {
  return (
    <Card withBorder p={0}>
      <Title order={5} p="sm" pb={4}>
        Cargas externas
      </Title>
      <Table verticalSpacing={2} className="num" fz="xs">
        <Table.Thead>
          <Table.Tr>
            <Table.Th>Carga</Table.Th>
            <Table.Th ta="right">Fuerza [N] (+ arriba)</Table.Th>
            <Table.Th ta="right">Punto x · y · z [mm]</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {section.configuration.external_loads.map((l) => (
            <Table.Tr key={l.id}>
              <Table.Td>{l.name}</Table.Td>
              <Table.Td ta="right">{fmt(l.force_z_n, 2, { sign: true })}</Table.Td>
              <Table.Td ta="right">{vec(l.point_m)}</Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Card>
  );
}

// --- ensayo -----------------------------------------------------------------------------------

function sizeText(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${fmt(bytes / (1024 * 1024), 1)} MB`;
  return `${fmt(bytes / 1024, 0)} KB`;
}

function TestSessionView({ section, reportId }: { section: TestSessionSection; reportId: number }) {
  const s = section.session;
  const a = section.analysis;
  const photos = s.attachments.filter((x) => x.mime.startsWith("image/"));
  const others = s.attachments.filter((x) => !x.mime.startsWith("image/"));
  return (
    <Stack gap="sm">
      <Card withBorder p="sm">
        <Title order={4}>Ensayo «{s.name}»</Title>
        <Text size="sm">
          {dateFmt.format(new Date(s.performed_at))}
          {s.operator && ` · ${s.operator}`}
          {s.location && ` · ${s.location}`}
        </Text>
        <Text size="sm" c="dimmed">
          Agua del ensayo: ρ = {fmt(s.water_density_kg_m3, 1)} kg/m³
          {s.water_density_sigma_kg_m3 !== null && s.water_density_sigma_kg_m3 !== undefined &&
            ` ± ${fmt(s.water_density_sigma_kg_m3, 1)}`}
          {s.water_temperature_c !== null && s.water_temperature_c !== undefined &&
            ` a ${fmt(s.water_temperature_c, 1)} °C`}
          {" · "}configuración ensayada «{s.configuration_name}» (huella {s.content_hash.slice(0, 16)})
        </Text>
        {s.notes && (
          <Text size="sm" mt={4} style={{ whiteSpace: "pre-wrap" }}>
            {s.notes}
          </Text>
        )}
      </Card>

      <Card withBorder p={0}>
        <Title order={5} p="sm" pb={4}>
          Mediciones
        </Title>
        <Table verticalSpacing={3} className="num" fz="sm">
          <Table.Tbody>
            {s.measurements.map((m) => (
              <Table.Tr key={m.id}>
                <Table.Td w={260}>
                  {KINDS[m.data.kind].code} · {KINDS[m.data.kind].title}
                </Table.Td>
                <Table.Td>
                  {summaryOf(m.data)}
                  {(m.instrument || m.notes) && (
                    <Text size="xs" c="dimmed">
                      {[m.instrument, m.notes].filter(Boolean).join(" · ")}
                    </Text>
                  )}
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Card>

      <Card withBorder p="sm">
        <Group justify="space-between">
          <Title order={5}>Modelo frente a medido</Title>
          <Group gap="xs">
            <Text size="xs" c="dimmed">
              Tolerancias: flotabilidad ± {fmt(section.tolerance_net_buoyancy_kg, 2)} kg, cabeceo ±{" "}
              {fmt(section.tolerance_pitch_deg, 1)}°
            </Text>
            {a && <ValidationBadge within={a.validation.within} />}
          </Group>
        </Group>
        {section.analysis_error && <Alert color="orange">{section.analysis_error}</Alert>}
        {a && (
          <>
            <List size="sm" spacing={2} my="xs">
              {a.diagnosis.map((line) => (
                <List.Item key={line}>{line}</List.Item>
              ))}
            </List>
            <ComparisonTable rows={a.comparisons} />
          </>
        )}
      </Card>

      {a && a.adjustments.length > 0 && (
        <Card withBorder p={0}>
          <Title order={5} p="sm" pb={4}>
            Correcciones más probables
          </Title>
          <Table verticalSpacing={2} className="num" fz="sm">
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Componente</Table.Th>
                <Table.Th>Dato</Table.Th>
                <Table.Th ta="right">Corrección</Table.Th>
                <Table.Th ta="right">en σ</Table.Th>
                <Table.Th ta="right">σ tras el ensayo</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {a.adjustments.map((x) => (
                <Table.Tr key={`${x.component_id}:${x.variable}`}>
                  <Table.Td>{x.component_name}</Table.Td>
                  <Table.Td>{VARIABLE_LABEL[x.variable]}</Table.Td>
                  <Table.Td ta="right">{adjustmentValue(x, x.shift, true)}</Table.Td>
                  <Table.Td ta="right">{fmt(Math.abs(x.score), 1)}σ</Table.Td>
                  <Table.Td ta="right">{fmt((100 * x.posterior_sigma) / x.prior_sigma, 0)} %</Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
          <Text size="xs" c="dimmed" px="sm" py={4}>
            Pistas de qué revisar o medir, no mediciones de cada pieza (spec §2.8).
          </Text>
        </Card>
      )}

      {s.attachments.length > 0 && (
        <Card withBorder p="sm">
          <Title order={5}>Fotos y adjuntos</Title>
          {photos.length > 0 && (
            <SimpleGrid cols={{ base: 1, sm: 2, md: 3 }} mt="xs">
              {photos.map((p) => (
                <div key={p.id} className="report-photo-card">
                  <img className="report-photo" src={api.reportFileUrl(reportId, p.sha256)} alt={p.caption || p.filename} />
                  <Text size="xs">{p.caption || p.filename}</Text>
                </div>
              ))}
            </SimpleGrid>
          )}
          {others.length > 0 && (
            <List size="sm" mt="xs">
              {others.map((o) => (
                <List.Item key={o.id}>
                  <Anchor href={api.reportFileUrl(reportId, o.sha256)} target="_blank">
                    {o.filename}
                  </Anchor>{" "}
                  <Text span size="xs" c="dimmed">
                    {o.caption && `${o.caption} · `}
                    {sizeText(o.size_bytes)} · SHA-256 {o.sha256.slice(0, 16)}
                  </Text>
                </List.Item>
              ))}
            </List>
          )}
        </Card>
      )}

      <ConfigurationHeading section={section.model} title="Modelo de la configuración ensayada" />
      {section.model.result && (
        <ResultsPanel result={section.model.result} uncertainty={section.model.uncertainty ?? null} />
      )}
      <ComponentsTable components={section.model.configuration.components} />
    </Stack>
  );
}

// --- comparación -------------------------------------------------------------------------------

function ComparisonSectionView({ section }: { section: ComparisonSection }) {
  return (
    <Stack gap="sm">
      <div>
        <Title order={4}>Comparación</Title>
        <Text size="sm" c="dimmed">
          {section.configurations.map((c, i) => (
            <span key={c.id}>
              {i > 0 && " · "}
              {"ABCD"[i]}: «{c.name}» (huella {c.content_hash?.slice(0, 12) ?? "—"})
            </span>
          ))}
        </Text>
      </div>
      {section.comparison && <ComparisonView data={section.comparison} links={false} />}
      {section.configurations.map((c, i) => (
        <div key={c.id}>
          <Text fw={600} size="sm" mt="xs">
            {"ABCD"[i]} · {c.name}
          </Text>
          <ComponentsTable components={c.components} />
        </div>
      ))}
    </Stack>
  );
}

export function ReportKindBadge({ kind }: { kind: ReportKind }) {
  const color = kind === "test_session" ? "grape" : kind === "comparison" ? "cyan" : "blue";
  return (
    <Badge size="xs" variant="light" color={color}>
      {KIND_LABEL[kind].replace("Informe de ", "")}
    </Badge>
  );
}
