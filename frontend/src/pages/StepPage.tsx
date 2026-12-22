// Importar un STEP desde la web (incremento 11): ejes, reglas con su previsualización al
// momento, generar los componentes y las formas en segundo plano, y aplicarlos a una
// configuración. Es lo mismo que `rovlab reglas-step` + `rovlab importar-step`.
import {
  ActionIcon,
  Alert,
  Anchor,
  Badge,
  Breadcrumbs,
  Button,
  Card,
  Checkbox,
  Code,
  Collapse,
  FileButton,
  Grid,
  Group,
  List,
  Loader,
  Modal,
  NumberInput,
  Progress,
  Select,
  SimpleGrid,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
  Tooltip,
} from "@mantine/core";
import { useDebouncedValue } from "@mantine/hooks";
import {
  IconArrowDown,
  IconArrowUp,
  IconChevronDown,
  IconChevronRight,
  IconDownload,
  IconPlayerPlay,
  IconPlus,
  IconTrash,
  IconUpload,
  IconWand,
} from "@tabler/icons-react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { CellClassParams, ColDef, RowClickedEvent } from "ag-grid-community";
import { themeQuartz } from "ag-grid-community";
import { AgGridReact } from "ag-grid-react";
import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import {
  api,
  type RuleRow,
  type StepJob,
  type StepModel,
  type StepOptions,
  type StepPreview,
  type StepPreviewComponent,
  type StepSettings,
} from "../api/client";
import { stepStatus } from "../components/StepModelsCard";
import { useAuth } from "../lib/auth";
import { notifyError, notifyOk } from "../lib/notify";
import { fmt } from "../lib/units";

const gridTheme = themeQuartz.withParams({
  fontSize: 13,
  headerFontSize: 12,
  rowHeight: 30,
  headerHeight: 34,
  spacing: 5,
});

const TYPES = ["", "solido", "estanco", "inundado", "espuma", "lastre", "cable", "aire_atrapado", "excluir"];
const VOLUME_MODES = ["", "geometria", "envolvente"];
const SOURCES = ["", "medido", "fabricante", "cad", "solidworks", "openscad", "estimado"];
const AXIS_OPTIONS = ["x", "-x", "y", "-y", "z", "-z"].map((v) => ({
  value: v,
  label: `${v.startsWith("-") ? "−" : "+"}${v.replace("-", "").toUpperCase()} del CAD`,
}));
const DEFAULT_OPTIONS: StepOptions = {
  voxel_mm: 1,
  closing_mm: 3,
  cell_mm: 4,
  mesh_mm: 1,
  shapes: true,
  meshes: true,
};
/** Densidad del agua dulce a 20 °C, para la cifra orientativa de la previsualización. */
const FRESH_WATER = 998.2;

type Row = RuleRow & { key: number };
let nextKey = 1;
const withKey = (r: Partial<RuleRow>): Row => ({
  patron: "",
  tipo: "",
  volumen: "",
  masa: "",
  densidad: "",
  fuente_masa: "",
  grupo: "",
  notas: "",
  ...r,
  key: nextKey++,
});
const isComment = (r: RuleRow) => r.patron.trim().startsWith("#");

function active(job: StepJob | null | undefined): boolean {
  return !!job && (job.state === "queued" || job.state === "running");
}

export function StepPage() {
  const stepId = Number(useParams().stepId);
  const { canEdit } = useAuth();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const step = useQuery({
    queryKey: ["step-model", stepId],
    queryFn: () => api.stepModel(stepId),
    refetchInterval: (q) => (active(q.state.data?.job) ? 1500 : false),
  });
  const data = step.data;
  const rov = useQuery({
    queryKey: ["rov", data?.rov_id],
    queryFn: () => api.rov(data!.rov_id),
    enabled: !!data,
  });

  // Ajustes que se editan (se cargan una vez, al leer el STEP).
  const [rows, setRows] = useState<Row[]>([]);
  const [axes, setAxes] = useState<[string, string, string]>(["", "", ""]);
  const [origin, setOrigin] = useState<[number, number, number]>([0, 0, 0]);
  const [options, setOptions] = useState<StepOptions>(DEFAULT_OPTIONS);
  const [dirty, setDirty] = useState(false);
  const loaded = useRef<number | null>(null);
  useEffect(() => {
    if (!data || !data.analyzed || loaded.current === data.id) return;
    loaded.current = data.id;
    const s = data.settings;
    setRows((s.rules ?? []).map(withKey));
    const tokens = (s.axes || "").split(",").map((t) => t.trim());
    setAxes(tokens.length === 3 ? (tokens as [string, string, string]) : ["", "", ""]);
    setOrigin((s.origin_mm as [number, number, number] | undefined) ?? [0, 0, 0]);
    setOptions({ ...DEFAULT_OPTIONS, ...s.options });
    setDirty(false);
  }, [data]);

  const settings: StepSettings = useMemo(
    () => ({
      rules: rows.map(({ key: _key, ...r }) => r),
      axes: axes.every(Boolean) ? axes.join(",") : "",
      origin_mm: origin,
      options,
    }),
    [rows, axes, origin, options],
  );
  const [debounced] = useDebouncedValue(settings, 400);
  const preview = useQuery({
    queryKey: ["step-preview", stepId, debounced],
    queryFn: () => api.previewStep(stepId, debounced),
    enabled: !!data?.analyzed,
    placeholderData: keepPreviousData,
  });

  const change = (f: () => void) => {
    f();
    setDirty(true);
  };
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ["step-model", stepId] });
    if (data) void queryClient.invalidateQueries({ queryKey: ["step-models", data.rov_id] });
  };
  const save = useMutation({
    mutationFn: () => api.saveStepSettings(stepId, settings),
    onSuccess: () => {
      setDirty(false);
      refresh();
      notifyOk("Reglas guardadas.");
    },
    onError: (e) => notifyError(e),
  });
  const generate = useMutation({
    mutationFn: () => api.generateStep(stepId, settings),
    onSuccess: () => {
      setDirty(false);
      refresh();
    },
    onError: (e) => notifyError(e, "No se puede generar"),
  });
  const cancel = useMutation({ mutationFn: () => api.cancelStepJob(stepId), onSuccess: refresh });
  const reread = useMutation({ mutationFn: () => api.analyzeStep(stepId), onSuccess: refresh });
  const remove = useMutation({
    mutationFn: () => api.deleteStepModel(stepId),
    onSuccess: () => {
      if (data) {
        void queryClient.invalidateQueries({ queryKey: ["step-models", data.rov_id] });
        navigate(`/rovs/${data.rov_id}`);
      }
    },
    onError: (e) => notifyError(e),
  });
  const [confirmDelete, setConfirmDelete] = useState(false);

  // Cuando termina un trabajo, la previsualización puede cambiar (envolventes en caché).
  const lastState = useRef<string | undefined>(undefined);
  useEffect(() => {
    const state = data?.job?.state;
    if (lastState.current && lastState.current !== state && !active(data?.job)) {
      void queryClient.invalidateQueries({ queryKey: ["step-preview", stepId] });
      if (data?.job?.state === "done" && data.job.kind === "generate") notifyOk("Componentes y formas generados.");
    }
    lastState.current = state;
  }, [data?.job, data?.job?.state, queryClient, stepId]);

  const [selectedRow, setSelectedRow] = useState<number | null>(null);

  if (step.isLoading) return <Loader />;
  if (step.error) return <Alert color="red">{step.error.message}</Alert>;
  if (!data) return null;
  const status = stepStatus(data);
  const editable = canEdit && !active(data.job);

  return (
    <Stack maw={1400} mx="auto">
      <Breadcrumbs>
        <Anchor component={Link} to="/">
          ROV
        </Anchor>
        <Anchor component={Link} to={`/rovs/${data.rov_id}`}>
          {rov.data?.code ?? "…"}
        </Anchor>
        <Text>{data.filename}</Text>
      </Breadcrumbs>
      <Group justify="space-between" align="flex-end">
        <div>
          <Title order={2}>{data.filename}</Title>
          <Text c="dimmed" size="sm">
            STEP de {fmt(data.size_bytes / 1e6, 1)} MB, subido por {data.uploaded_by || "—"}
            {data.analyzed && ` · ${data.components} componentes`}
            {data.root_name && ` · ensamblaje «${data.root_name}»`}
          </Text>
        </div>
        <Group gap="xs">
          <Badge color={status.color} variant="light" size="lg">
            {status.label}
          </Badge>
          {canEdit && (
            <Button
              variant="subtle"
              color="red"
              leftSection={<IconTrash size={16} />}
              onClick={() => setConfirmDelete(true)}
            >
              Borrar
            </Button>
          )}
        </Group>
      </Group>

      {data.job && (active(data.job) || data.job.state === "error") && (
        <JobCard job={data.job} onCancel={canEdit ? () => cancel.mutate() : undefined} />
      )}

      {!data.analyzed ? (
        !active(data.job) && (
          <Alert color="orange" title="El STEP no se ha leído">
            <Text size="sm" mb="xs">
              {data.job?.state === "cancelled"
                ? "Se canceló la lectura."
                : "La lectura falló o se interrumpió (por ejemplo, al reiniciar el servidor)."}
            </Text>
            {canEdit && (
              <Button size="xs" onClick={() => reread.mutate()} loading={reread.isPending}>
                Volver a leer
              </Button>
            )}
          </Alert>
        )
      ) : (
        <>
          {data.cad_warnings.length > 0 && (
            <Alert color="yellow" title="Avisos al leer el STEP">
              <List size="sm">
                {data.cad_warnings.map((w) => (
                  <List.Item key={w}>{w}</List.Item>
                ))}
              </List>
            </Alert>
          )}
          <AxesCard
            axes={axes}
            origin={origin}
            editable={editable}
            onAxes={(a) => change(() => setAxes(a))}
            onOrigin={(o) => change(() => setOrigin(o))}
          />
          <RulesCard
            stepId={stepId}
            rows={rows}
            settings={settings}
            editable={editable}
            preview={preview.data}
            selectedRow={selectedRow}
            onSelectRow={setSelectedRow}
            onRows={(r) => change(() => setRows(r))}
            filename={data.filename}
          />
          <PreviewCard
            preview={preview.data}
            loading={preview.isFetching}
            error={preview.error?.message}
            onPickRow={setSelectedRow}
          />
          <GenerateCard
            data={data}
            options={options}
            editable={editable}
            dirty={dirty}
            canGenerate={!!preview.data?.ok && !preview.isFetching}
            saving={save.isPending}
            generating={generate.isPending}
            onOptions={(o) => change(() => setOptions(o))}
            onSave={() => save.mutate()}
            onGenerate={() => generate.mutate()}
          />
          {data.result && (
            <ResultCard
              data={data}
              canEdit={canEdit}
              drafts={(rov.data?.configurations ?? []).filter((c) => c.status === "draft")}
            />
          )}
        </>
      )}
      <Modal opened={confirmDelete} onClose={() => setConfirmDelete(false)} title="Borrar el STEP">
        <Text size="sm" mb="md">
          Se borran el STEP, sus reglas y lo generado. Las configuraciones a las que ya se
          aplicó no cambian. Si quieres conservar las reglas, descárgalas antes en CSV.
        </Text>
        <Group justify="flex-end">
          <Button variant="default" onClick={() => setConfirmDelete(false)}>
            Cancelar
          </Button>
          <Button color="red" onClick={() => remove.mutate()} loading={remove.isPending}>
            Borrar
          </Button>
        </Group>
      </Modal>
    </Stack>
  );
}

function JobCard(props: { job: StepJob; onCancel?: () => void }) {
  const { job } = props;
  const [showLog, setShowLog] = useState(false);
  const running = active(job);
  const what = job.kind === "analyze" ? "Leyendo el STEP" : "Generando los componentes y las formas";
  return (
    <Card withBorder p="sm">
      <Group justify="space-between" mb={6}>
        <Group gap="xs">
          {running && <Loader size="xs" />}
          <Text fw={600} size="sm">
            {job.state === "error" ? `${what}: ha fallado` : what}
          </Text>
        </Group>
        <Group gap="xs">
          {job.log.length > 0 && (
            <Button size="compact-xs" variant="subtle" onClick={() => setShowLog(!showLog)}>
              {showLog ? "Ocultar detalle" : "Ver detalle"}
            </Button>
          )}
          {running && props.onCancel && (
            <Button size="compact-xs" variant="light" color="red" onClick={props.onCancel}>
              Cancelar
            </Button>
          )}
        </Group>
      </Group>
      {running && (
        <Progress
          value={job.total > 0 ? (100 * job.done) / job.total : 100}
          animated
          striped={job.total === 0}
          mb={4}
        />
      )}
      <Text size="xs" c={job.state === "error" ? "red" : "dimmed"}>
        {job.state === "error" ? job.error : job.message}
        {running && job.total > 0 && ` (${job.done + 1} de ${job.total})`}
      </Text>
      {running && job.kind === "analyze" && (
        <Text size="xs" c="dimmed">
          Un STEP grande tarda unos minutos en leerse. Puedes salir de esta página: sigue en el
          servidor.
        </Text>
      )}
      <Collapse expanded={showLog}>
        <Code block mt={6} style={{ maxHeight: 200, overflow: "auto" }}>
          {job.log.join("\n")}
        </Code>
      </Collapse>
    </Card>
  );
}

function AxesCard(props: {
  axes: [string, string, string];
  origin: [number, number, number];
  editable: boolean;
  onAxes: (a: [string, string, string]) => void;
  onOrigin: (o: [number, number, number]) => void;
}) {
  const labels = ["X proa (adelante)", "Y babor (izquierda)", "Z arriba"];
  return (
    <Card withBorder p="sm">
      <Title order={5}>Ejes y origen</Title>
      <Text size="xs" c="dimmed" mb="xs">
        Qué eje del CAD corresponde a cada eje del ROV. En el 10inchRov de SolidWorks: X proa = +Z,
        Y babor = +X y Z arriba = +Y. El origen es el punto del CAD que será el (0, 0, 0) del ROV.
      </Text>
      <SimpleGrid cols={{ base: 2, md: 6 }}>
        {labels.map((label, i) => (
          <Select
            key={label}
            label={label}
            data={AXIS_OPTIONS}
            value={props.axes[i] || null}
            placeholder="Elige"
            disabled={!props.editable}
            onChange={(v) => {
              const next = [...props.axes] as [string, string, string];
              next[i] = v ?? "";
              props.onAxes(next);
            }}
          />
        ))}
        {["Origen X", "Origen Y", "Origen Z"].map((label, i) => (
          <NumberInput
            key={label}
            label={`${label} del CAD [mm]`}
            value={props.origin[i]}
            decimalSeparator=","
            disabled={!props.editable}
            onChange={(v) => {
              const next = [...props.origin] as [number, number, number];
              next[i] = typeof v === "number" ? v : Number(String(v).replace(",", ".")) || 0;
              props.onOrigin(next);
            }}
          />
        ))}
      </SimpleGrid>
    </Card>
  );
}

function RulesCard(props: {
  stepId: number;
  rows: Row[];
  settings: StepSettings;
  editable: boolean;
  preview: StepPreview | undefined;
  selectedRow: number | null;
  onSelectRow: (i: number | null) => void;
  onRows: (rows: Row[]) => void;
  filename: string;
}) {
  const { rows } = props;
  const grid = useRef<AgGridReact<Row>>(null);
  const [replace, setReplace] = useState<{ rows: Row[]; what: string } | null>(null);

  // Qué componentes usa cada fila (para la columna «Encaja con»).
  const uses = useMemo(() => {
    const out = new Map<number, string[]>();
    for (const c of props.preview?.components ?? []) {
      if (c.rule) out.set(c.rule.row, [...(out.get(c.rule.row) ?? []), c.id]);
      for (const p of c.parts) if (p.rule) out.set(p.rule.row, [...(out.get(p.rule.row) ?? []), p.path]);
    }
    return out;
  }, [props.preview]);

  useEffect(() => {
    const api = grid.current?.api;
    if (!api || props.selectedRow === null) return;
    const node = api.getDisplayedRowAtIndex(props.selectedRow);
    if (node) {
      node.setSelected(true, true);
      api.ensureIndexVisible(props.selectedRow, "middle");
    }
  }, [props.selectedRow]);

  const set = (key: number, field: keyof RuleRow, value: string) =>
    props.onRows(rows.map((r) => (r.key === key ? { ...r, [field]: value } : r)));

  const columns = useMemo<ColDef<Row>[]>(() => {
    const editable = (p: { data: Row | undefined }) => props.editable && !!p.data && !isComment(p.data);
    const select = (field: keyof RuleRow, values: string[], width: number, headerName: string): ColDef<Row> => ({
      field,
      headerName,
      width,
      editable,
      cellEditor: "agSelectCellEditor",
      cellEditorParams: { values },
    });
    return [
      {
        headerName: "#",
        width: 52,
        valueGetter: (p) => (p.node?.rowIndex ?? 0) + 1,
        cellClass: "num",
      },
      {
        field: "patron",
        headerName: "Patrón (componente o Conjunto/Pieza; * y ?)",
        flex: 2,
        minWidth: 240,
        editable: props.editable,
        cellClass: (p: CellClassParams<Row>) => (p.data && isComment(p.data) ? "rule-comment" : ""),
      },
      select("tipo", TYPES, 120, "Tipo"),
      select("volumen", VOLUME_MODES, 110, "Volumen"),
      { field: "masa", headerName: "Masa [kg]", width: 95, editable, cellClass: "num" },
      { field: "densidad", headerName: "Densidad [kg/m³]", width: 125, editable, cellClass: "num" },
      select("fuente_masa", SOURCES, 115, "Fuente masa"),
      { field: "grupo", headerName: "Grupo", width: 110, editable },
      { field: "notas", headerName: "Notas", flex: 1, minWidth: 160, editable: props.editable },
      {
        headerName: "Encaja con",
        width: 170,
        valueGetter: (p) => {
          if (!p.data || isComment(p.data)) return "";
          const list = uses.get(p.node?.rowIndex ?? -1) ?? [];
          return list.length === 0 ? "nada" : list.length <= 2 ? list.join(", ") : `${list.length} elementos`;
        },
        tooltipValueGetter: (p) => (uses.get(p.node?.rowIndex ?? -1) ?? []).join(", "),
        cellClass: (p: CellClassParams<Row>) => (p.value === "nada" ? "rule-unused" : ""),
      },
    ];
  }, [props.editable, uses]);

  const selectedIndex = props.selectedRow;
  const move = (delta: number) => {
    if (selectedIndex === null) return;
    const to = selectedIndex + delta;
    if (to < 0 || to >= rows.length) return;
    const next = [...rows];
    const [item] = next.splice(selectedIndex, 1);
    next.splice(to, 0, item!);
    props.onRows(next);
    props.onSelectRow(to);
  };

  const addRows = (extra: RuleRow[], what: string) => {
    if (extra.length === 0) {
      notifyOk(`No hay ${what}.`);
      return;
    }
    props.onRows([...rows, ...extra.map(withKey)]);
    notifyOk(`${extra.length} fila${extra.length === 1 ? "" : "s"} añadida${extra.length === 1 ? "" : "s"} al final: completa el tipo y la masa o la densidad.`);
  };

  return (
    <Card withBorder p="sm">
      <Group justify="space-between" mb={4} align="flex-start">
        <div>
          <Title order={5}>Reglas</Title>
          <Text size="xs" c="dimmed" maw={820}>
            Cada fila da significado físico a un componente o a una pieza: su tipo (estanco,
            espuma…), si empuja por el material (geometría) o por todo lo que encierra (envolvente:
            carcasas con aire), y su masa real o la densidad del material. La primera fila que
            encaja gana, así que el orden importa. Las filas que empiezan por # son comentarios.
          </Text>
        </div>
      </Group>
      {props.editable && (
        <Group gap="xs" mb="xs">
          <Button size="xs" variant="default" leftSection={<IconPlus size={14} />} onClick={() => props.onRows([...rows, withKey({})])}>
            Añadir fila
          </Button>
          <Tooltip label="Una fila por cada componente o pieza que aún no tiene regla" withArrow>
            <Button
              size="xs"
              variant="light"
              leftSection={<IconWand size={14} />}
              onClick={() =>
                api
                  .stepMissingRules(props.stepId, props.settings)
                  .then((r) => addRows(r, "componentes ni piezas sin regla"))
                  .catch((e: unknown) => notifyError(e))
              }
            >
              Añadir las que faltan
            </Button>
          </Tooltip>
          <FileButton
            accept=".csv,text/csv"
            onChange={(f) => {
              if (!f) return;
              api
                .parseStepRules(f)
                .then((out) => {
                  for (const i of out.issues) notifyError(i.message, "Al leer el CSV de reglas");
                  setReplace({ rows: out.rows.map(withKey), what: `el CSV «${f.name}»` });
                })
                .catch((e: unknown) => notifyError(e));
            }}
          >
            {(p) => (
              <Button {...p} size="xs" variant="default" leftSection={<IconUpload size={14} />}>
                Cargar CSV de reglas
              </Button>
            )}
          </FileButton>
          <Button
            size="xs"
            variant="default"
            onClick={() =>
              api
                .stepRulesTemplate(props.stepId)
                .then((r) => setReplace({ rows: r.map(withKey), what: "la plantilla del STEP" }))
                .catch((e: unknown) => notifyError(e))
            }
          >
            Plantilla del STEP
          </Button>
          <Group gap={2} ml="auto">
            <Tooltip label="Subir la fila seleccionada" withArrow>
              <ActionIcon variant="default" disabled={selectedIndex === null} onClick={() => move(-1)} aria-label="Subir fila">
                <IconArrowUp size={14} />
              </ActionIcon>
            </Tooltip>
            <Tooltip label="Bajar la fila seleccionada" withArrow>
              <ActionIcon variant="default" disabled={selectedIndex === null} onClick={() => move(1)} aria-label="Bajar fila">
                <IconArrowDown size={14} />
              </ActionIcon>
            </Tooltip>
            <Tooltip label="Borrar la fila seleccionada" withArrow>
              <ActionIcon
                variant="default"
                color="red"
                disabled={selectedIndex === null}
                aria-label="Borrar fila"
                onClick={() => {
                  if (selectedIndex === null) return;
                  props.onRows(rows.filter((_, i) => i !== selectedIndex));
                  props.onSelectRow(null);
                }}
              >
                <IconTrash size={14} />
              </ActionIcon>
            </Tooltip>
          </Group>
        </Group>
      )}
      <div style={{ height: Math.min(560, 70 + 30 * Math.max(rows.length, 4)), width: "100%" }}>
        <AgGridReact<Row>
          ref={grid}
          theme={gridTheme}
          rowData={rows}
          columnDefs={columns}
          getRowId={(p) => String(p.data.key)}
          rowSelection={{ mode: "singleRow", checkboxes: false, enableClickSelection: true }}
          onRowClicked={(e: RowClickedEvent<Row>) => props.onSelectRow(e.rowIndex ?? null)}
          onCellValueChanged={(e) => {
            if (e.data && e.colDef.field) set(e.data.key, e.colDef.field as keyof RuleRow, String(e.newValue ?? ""));
          }}
          stopEditingWhenCellsLoseFocus
          tooltipShowDelay={300}
          overlayNoRowsTemplate="Sin reglas: pulsa «Añadir las que faltan» o «Plantilla del STEP», o carga un CSV de reglas."
          enterNavigatesVertically
          enterNavigatesVerticallyAfterEdit
        />
      </div>
      <Group justify="space-between" mt={6}>
        <Text size="xs" c="dimmed">
          Doble clic para editar. Masa en kg por instancia (con su fuente) o densidad en kg/m³ (masa
          = densidad × volumen del material). Una masa fija necesita fuente; una densidad sin fuente
          cuenta como «estimado».
        </Text>
        <Anchor size="xs" href={`/api/v1/step-models/${props.stepId}/rules.csv`}>
          <Group gap={4}>
            <IconDownload size={12} /> Descargar las reglas guardadas (CSV para la CLI)
          </Group>
        </Anchor>
      </Group>
      <Modal opened={replace !== null} onClose={() => setReplace(null)} title="Reglas">
        <Text size="sm" mb="md">
          {rows.length === 0
            ? `Se cargarán ${replace?.rows.length ?? 0} filas de ${replace?.what}.`
            : `Ya hay ${rows.length} filas. ¿Quieres sustituirlas por las ${replace?.rows.length ?? 0} de ${replace?.what} o añadirlas al final?`}
        </Text>
        <Group justify="flex-end">
          <Button variant="default" onClick={() => setReplace(null)}>
            Cancelar
          </Button>
          {rows.length > 0 && (
            <Button
              variant="light"
              onClick={() => {
                props.onRows([...rows, ...(replace?.rows ?? [])]);
                setReplace(null);
              }}
            >
              Añadir al final
            </Button>
          )}
          <Button
            onClick={() => {
              props.onRows(replace?.rows ?? []);
              props.onSelectRow(null);
              setReplace(null);
            }}
          >
            {rows.length === 0 ? "Cargar" : "Sustituir"}
          </Button>
        </Group>
      </Modal>
    </Card>
  );
}

function PreviewCard(props: {
  preview: StepPreview | undefined;
  loading: boolean;
  error: string | undefined;
  onPickRow: (row: number) => void;
}) {
  const p = props.preview;
  const [open, setOpen] = useState<Set<string>>(new Set());
  if (!p) return props.error ? <Alert color="red">{props.error}</Alert> : <Loader size="sm" />;
  const errors = p.issues.filter((i) => i.level === "error");
  const warnings = p.issues.filter((i) => i.level === "warning");
  const failing = p.components.filter((c) => c.errors.length > 0).length;
  const net = p.volume_m3 * FRESH_WATER - p.mass_kg;
  const toggle = (id: string) => {
    const next = new Set(open);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setOpen(next);
  };
  return (
    <Card withBorder p="sm">
      <Group justify="space-between" mb="xs">
        <Group gap="xs">
          <Title order={5}>Lo que saldría</Title>
          {props.loading && <Loader size="xs" />}
        </Group>
        <Badge color={p.ok ? "green" : "red"} variant="light">
          {p.ok ? "listo para generar" : `${failing || errors.length} por resolver`}
        </Badge>
      </Group>
      <SimpleGrid cols={{ base: 2, md: 4 }} mb="xs">
        <Figure label="Componentes" value={`${p.included}${p.excluded ? ` (+${p.excluded} excluidos)` : ""}`} />
        <Figure label="Masa total" value={`${fmt(p.mass_kg, 3)} kg`} />
        <Figure
          label="Volumen"
          value={`${fmt(p.volume_m3 * 1000, 3)} L${p.pending_envelopes ? " *" : ""}`}
        />
        <Figure
          label="Flotabilidad neta (agua dulce)"
          value={`${fmt(net, 3, { sign: true })} kg${p.pending_envelopes ? " *" : ""}`}
        />
      </SimpleGrid>
      {p.pending_envelopes > 0 && (
        <Text size="xs" c="dimmed" mb="xs">
          * Provisional: {p.pending_envelopes} envolvente{p.pending_envelopes > 1 ? "s" : ""} se
          calcula{p.pending_envelopes > 1 ? "n" : ""} al generar; mientras, cuenta el volumen del
          material.
        </Text>
      )}
      {errors.length > 0 && (
        <Alert color="red" mb="xs" p="xs">
          <List size="sm">
            {errors.map((i) => (
              <List.Item key={i.message}>{i.message}</List.Item>
            ))}
          </List>
        </Alert>
      )}
      {warnings.length > 0 && (
        <Alert color="yellow" mb="xs" p="xs">
          <List size="sm">
            {warnings.map((i) => (
              <List.Item key={i.message}>{i.message}</List.Item>
            ))}
          </List>
        </Alert>
      )}
      <Table verticalSpacing={4} highlightOnHover>
        <Table.Thead>
          <Table.Tr>
            <Table.Th w={28} />
            <Table.Th>Componente</Table.Th>
            <Table.Th>Regla</Table.Th>
            <Table.Th>Tipo</Table.Th>
            <Table.Th ta="right">Masa [kg]</Table.Th>
            <Table.Th>Fuente</Table.Th>
            <Table.Th ta="right">Volumen [L]</Table.Th>
            <Table.Th ta="right">CG x, y, z [mm]</Table.Th>
            <Table.Th>Notas</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {p.components.map((c) => (
            <Fragment key={c.id}>
              <PreviewRow c={c} open={open.has(c.id)} onToggle={() => toggle(c.id)} onPickRow={props.onPickRow} />
              {open.has(c.id) &&
                c.parts.map((part) => (
                  <Table.Tr key={`${c.id}/${part.path}`} style={{ background: "var(--mantine-color-gray-0)" }}>
                    <Table.Td />
                    <Table.Td pl="lg">
                      <Text size="xs">
                        {part.path}
                        {part.count > 1 && ` ×${part.count}`}
                      </Text>
                    </Table.Td>
                    <Table.Td colSpan={4}>
                      <RuleLink rule={part.rule} onPick={props.onPickRow} none="sin regla propia" />
                      {part.excluded && (
                        <Badge size="xs" ml={4} color="gray">
                          excluida
                        </Badge>
                      )}
                    </Table.Td>
                    <Table.Td ta="right" className="num">
                      <Text size="xs">{fmt(part.volume_m3 * 1000, 4)}</Text>
                    </Table.Td>
                    <Table.Td colSpan={2} />
                  </Table.Tr>
                ))}
            </Fragment>
          ))}
        </Table.Tbody>
      </Table>
    </Card>
  );
}

function Figure(props: { label: string; value: string }) {
  return (
    <div>
      <Text size="xs" c="dimmed">
        {props.label}
      </Text>
      <Text fw={600} className="num">
        {props.value}
      </Text>
    </div>
  );
}

function RuleLink(props: { rule: StepPreviewComponent["rule"]; onPick: (row: number) => void; none: string }) {
  if (!props.rule) {
    return (
      <Text span size="xs" c="dimmed">
        {props.none}
      </Text>
    );
  }
  const row = props.rule.row;
  return (
    <Anchor size="xs" component="button" type="button" onClick={() => props.onPick(row)}>
      fila {row + 1}: {props.rule.pattern}
    </Anchor>
  );
}

function PreviewRow(props: {
  c: StepPreviewComponent;
  open: boolean;
  onToggle: () => void;
  onPickRow: (row: number) => void;
}) {
  const { c } = props;
  const excluded = c.kind === "excluir";
  return (
    <Table.Tr style={excluded ? { opacity: 0.55 } : undefined}>
      <Table.Td>
        {c.parts.length > 0 && (
          <ActionIcon size="xs" variant="subtle" onClick={props.onToggle} aria-label={`Piezas de ${c.id}`}>
            {props.open ? <IconChevronDown size={14} /> : <IconChevronRight size={14} />}
          </ActionIcon>
        )}
      </Table.Td>
      <Table.Td>
        <Text size="sm" fw={500}>
          {c.id}
        </Text>
        {c.parts.length > 0 && (
          <Text size="xs" c="dimmed">
            subconjunto de {c.parts.reduce((n, p) => n + p.count, 0)} piezas
          </Text>
        )}
      </Table.Td>
      <Table.Td>
        {c.rule ? (
          <RuleLink rule={c.rule} onPick={props.onPickRow} none="" />
        ) : (
          <Text size="xs" c="red" fw={600}>
            sin regla
          </Text>
        )}
      </Table.Td>
      <Table.Td>
        <Text size="sm">
          {c.kind ?? "—"}
          {c.volume_mode === "envolvente" && (
            <Text span size="xs" c="dimmed">
              {" "}
              (envolvente)
            </Text>
          )}
        </Text>
      </Table.Td>
      <Table.Td ta="right" className="num">
        {c.mass_kg === null ? "—" : fmt(c.mass_kg, 3)}
      </Table.Td>
      <Table.Td>
        <Text size="xs">{c.mass_source ?? ""}</Text>
      </Table.Td>
      <Table.Td ta="right" className="num">
        {c.volume_m3 === null ? "—" : `${fmt(c.volume_m3 * 1000, 3)}${c.volume_pending ? " *" : ""}`}
      </Table.Td>
      <Table.Td ta="right" className="num">
        <Text size="xs">{c.cg_mm ? c.cg_mm.map((v) => fmt(v, 0)).join(", ") : "—"}</Text>
      </Table.Td>
      <Table.Td>
        {c.errors.map((e) => (
          <Text key={e} size="xs" c="red">
            {e}
          </Text>
        ))}
        {c.errors.length === 0 && (
          <Text size="xs" c="dimmed" lineClamp={2}>
            {c.notes}
          </Text>
        )}
      </Table.Td>
    </Table.Tr>
  );
}

function GenerateCard(props: {
  data: StepModel;
  options: StepOptions;
  editable: boolean;
  dirty: boolean;
  canGenerate: boolean;
  saving: boolean;
  generating: boolean;
  onOptions: (o: StepOptions) => void;
  onSave: () => void;
  onGenerate: () => void;
}) {
  const [more, setMore] = useState(false);
  const o = props.options;
  const num = (key: "cell_mm" | "mesh_mm" | "voxel_mm" | "closing_mm", label: string, min: number, max: number, help: string) => (
    <NumberInput
      label={label}
      description={help}
      value={o[key]}
      min={min}
      max={max}
      step={0.5}
      decimalSeparator=","
      disabled={!props.editable}
      onChange={(v) => typeof v === "number" && props.onOptions({ ...o, [key]: v })}
    />
  );
  return (
    <Card withBorder p="sm">
      <Group justify="space-between">
        <div>
          <Title order={5}>Generar</Title>
          <Text size="xs" c="dimmed" maw={760}>
            Calcula las envolventes, el CSV de componentes y las formas para la flotación en
            superficie y el 3D. Se hace en el servidor y puedes seguir usando la aplicación. Con el
            10inchRov tarda unos 8 minutos la primera vez y unos 3 cuando ya están las envolventes
            calculadas (por ejemplo, al cambiar solo una masa).
          </Text>
        </div>
        <Group gap="xs">
          {props.dirty && (
            <Badge color="orange" variant="light">
              cambios sin guardar
            </Badge>
          )}
          {props.editable && (
            <>
              <Button variant="default" onClick={props.onSave} loading={props.saving} disabled={!props.dirty}>
                Guardar reglas
              </Button>
              <Tooltip
                label={props.canGenerate ? "Guarda las reglas y genera" : "Resuelve antes lo que falta en las reglas"}
                withArrow
              >
                <Button
                  leftSection={<IconPlayerPlay size={16} />}
                  onClick={props.onGenerate}
                  loading={props.generating}
                  disabled={!props.canGenerate}
                >
                  Generar componentes y formas
                </Button>
              </Tooltip>
            </>
          )}
        </Group>
      </Group>
      <Button size="compact-xs" variant="subtle" mt={4} onClick={() => setMore(!more)}>
        {more ? "Ocultar opciones" : "Opciones"}
      </Button>
      <Collapse expanded={more}>
        <Grid mt="xs">
          <Grid.Col span={{ base: 6, md: 3 }}>{num("cell_mm", "Celda de las formas [mm]", 1, 20, "flotación en superficie (4)")}</Grid.Col>
          <Grid.Col span={{ base: 6, md: 3 }}>{num("mesh_mm", "Detalle de la malla [mm]", 0.05, 20, "malla del CAD para el 3D (1)")}</Grid.Col>
          <Grid.Col span={{ base: 6, md: 3 }}>{num("voxel_mm", "Vóxel de envolventes [mm]", 0.2, 10, "precisión de las envolventes (1)")}</Grid.Col>
          <Grid.Col span={{ base: 6, md: 3 }}>{num("closing_mm", "Holgura que se cierra [mm]", 0, 20, "rendijas de las carcasas (3)")}</Grid.Col>
          <Grid.Col span={12}>
            <Group>
              <Checkbox
                label="Generar las formas (flotación en superficie y 3D)"
                checked={o.shapes}
                disabled={!props.editable}
                onChange={(e) => props.onOptions({ ...o, shapes: e.currentTarget.checked })}
              />
              <Checkbox
                label="Incluir la malla del CAD (3D liso)"
                checked={o.meshes}
                disabled={!props.editable || !o.shapes}
                onChange={(e) => props.onOptions({ ...o, meshes: e.currentTarget.checked })}
              />
            </Group>
          </Grid.Col>
        </Grid>
      </Collapse>
    </Card>
  );
}

function ResultCard(props: {
  data: StepModel;
  canEdit: boolean;
  drafts: { id: number; name: string }[];
}) {
  const { data } = props;
  const raw = data.result!;
  const r = {
    ...raw,
    errors: raw.errors ?? [],
    warnings: raw.warnings ?? [],
    excluded: raw.excluded ?? [],
  };
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [name, setName] = useState(data.filename.replace(/\.[^.]+$/, ""));
  const [draft, setDraft] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);
  const apply = useMutation({
    mutationFn: (configurationId: number | null) =>
      api.applyStep(
        data.id,
        configurationId === null ? { name, notes: "" } : { configuration_id: configurationId, notes: "" },
      ),
    onSuccess: (c) => {
      void queryClient.invalidateQueries({ queryKey: ["rov", data.rov_id] });
      void queryClient.invalidateQueries({ queryKey: ["configuration", c.id] });
      notifyOk(`«${c.name}»: ${c.components.length} componentes del STEP.`);
      navigate(`/configurations/${c.id}`);
    },
    onError: (e) => notifyError(e),
  });
  const ok = r.errors.length === 0 && data.result_ok;
  return (
    <Card withBorder p="sm">
      <Group justify="space-between" mb="xs">
        <Group gap="xs">
          <Title order={5}>Resultado</Title>
          <Badge color={!ok ? "red" : r.current ? "green" : "orange"} variant="light">
            {!ok ? "con errores" : r.current ? "al día" : "generado con otras reglas"}
          </Badge>
          {data.result_at && (
            <Text size="xs" c="dimmed">
              {new Intl.DateTimeFormat("es-ES", { dateStyle: "short", timeStyle: "short" }).format(new Date(data.result_at))}
            </Text>
          )}
        </Group>
        {ok && (
          <Group gap="xs">
            <Anchor size="sm" href={`/api/v1/step-models/${data.id}/result.csv`}>
              <Group gap={4}>
                <IconDownload size={14} /> CSV
              </Group>
            </Anchor>
            {r.has_shapes && (
              <Anchor size="sm" href={`/api/v1/step-models/${data.id}/result.rovformas`}>
                <Group gap={4}>
                  <IconDownload size={14} /> .rovformas
                </Group>
              </Anchor>
            )}
          </Group>
        )}
      </Group>
      {r.errors.length > 0 && (
        <Alert color="red" mb="xs">
          <List size="sm">
            {r.errors.map((e) => (
              <List.Item key={e}>{e}</List.Item>
            ))}
          </List>
        </Alert>
      )}
      {ok && (
        <>
          <SimpleGrid cols={{ base: 2, md: 4 }} mb="xs">
            <Figure label="Componentes" value={`${r.components}${r.excluded.length ? ` (+${r.excluded.length} excluidos)` : ""}`} />
            <Figure label="Masa total" value={`${fmt(r.mass_kg, 3)} kg`} />
            <Figure label="Volumen" value={`${fmt(r.volume_m3 * 1000, 3)} L`} />
            <Figure
              label="Formas"
              value={r.has_shapes ? `${r.shapes}${r.triangles ? ` · ${fmt(r.triangles / 1000, 0)} mil triángulos` : ""}` : "no generadas"}
            />
          </SimpleGrid>
          {r.warnings.length > 0 && (
            <Alert color="yellow" mb="xs" p="xs" title={`${r.warnings.length} aviso${r.warnings.length > 1 ? "s" : ""}`}>
              <List size="xs">
                {r.warnings.slice(0, 12).map((w) => (
                  <List.Item key={w}>{w}</List.Item>
                ))}
              </List>
            </Alert>
          )}
          {!r.current && (
            <Text size="xs" c="orange.8" mb="xs">
              Las reglas, los ejes o las opciones han cambiado desde que se generó: vuelve a generar
              para aplicar lo nuevo.
            </Text>
          )}
          {props.canEdit && (
            <Grid align="flex-end">
              <Grid.Col span={{ base: 12, md: 6 }}>
                <Group align="flex-end" gap="xs">
                  <TextInput
                    label="Configuración nueva"
                    value={name}
                    onChange={(e) => setName(e.currentTarget.value)}
                    style={{ flex: 1 }}
                  />
                  <Button onClick={() => apply.mutate(null)} loading={apply.isPending && !confirm} disabled={!name.trim()}>
                    Crear configuración
                  </Button>
                </Group>
              </Grid.Col>
              <Grid.Col span={{ base: 12, md: 6 }}>
                <Group align="flex-end" gap="xs">
                  <Select
                    label="O reemplazar los componentes de un borrador"
                    placeholder={props.drafts.length ? "Elige el borrador" : "No hay borradores"}
                    data={props.drafts.map((d) => ({ value: String(d.id), label: d.name }))}
                    value={draft}
                    onChange={setDraft}
                    disabled={props.drafts.length === 0}
                    style={{ flex: 1 }}
                  />
                  <Button variant="light" disabled={!draft} onClick={() => setConfirm(true)}>
                    Reemplazar
                  </Button>
                </Group>
              </Grid.Col>
            </Grid>
          )}
        </>
      )}
      <Modal opened={confirm} onClose={() => setConfirm(false)} title="Reemplazar los componentes">
        <Text size="sm" mb="md">
          Se borran los componentes del borrador «{props.drafts.find((d) => String(d.id) === draft)?.name}» y
          se ponen los {r.components} del STEP, con sus formas. Las cargas externas se conservan. El
          cambio queda en el historial de la configuración.
        </Text>
        <Group justify="flex-end">
          <Button variant="default" onClick={() => setConfirm(false)}>
            Cancelar
          </Button>
          <Button color="orange" loading={apply.isPending} onClick={() => apply.mutate(Number(draft))}>
            Reemplazar
          </Button>
        </Group>
      </Modal>
    </Card>
  );
}
