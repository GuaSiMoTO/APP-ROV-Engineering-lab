import {
  Alert,
  Anchor,
  Breadcrumbs,
  Button,
  Card,
  Grid,
  Group,
  Loader,
  Menu,
  Modal,
  Stack,
  Text,
  Textarea,
  TextInput,
  Title,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import {
  IconArrowsDiff,
  IconBooks,
  IconCopy,
  IconRuler2,
  IconScale,
  IconDots,
  IconDownload,
  IconFileText,
  IconFlask,
  IconFileImport,
  IconHistory,
  IconLock,
  IconPlus,
  IconTrash,
} from "@tabler/icons-react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import {
  api,
  type Component,
  type ComponentPatch,
  type Configuration,
  type Contribution,
  type ExternalLoad,
  type ExternalLoadIn,
  waterBody,
} from "../api/client";
import { AuditDrawer } from "../components/AuditDrawer";
import { ComponentGrid } from "../components/ComponentGrid";
import { CompressionModal } from "../components/CompressionModal";
import { ImportDialog } from "../components/ImportDialog";
import { LibraryModal } from "../components/LibraryModal";
import { LoadsCard } from "../components/LoadsCard";
import { ReportModal } from "../components/ReportModal";
import { ResultsPanel } from "../components/ResultsPanel";
import { RovViews } from "../components/RovViews";
import { SurfaceCard } from "../components/SurfaceCard";
import { TrimTable } from "../components/TrimTable";
import { UncertaintyCard } from "../components/UncertaintyCard";
import { Viewer3DCard } from "../components/Viewer3DCard";
import { useAuth } from "../lib/auth";
import { notifyError, notifyOk } from "../lib/notify";
import { useBgMin, useDepth, useWater, waterName } from "../lib/water";
import { fmt } from "../lib/units";
import { WaterBar } from "../components/WaterBar";
import { StatusBadge } from "./RovPage";
import { SessionModal } from "./TestSessionPage";

const NEW_COMPONENT = {
  name: "Nuevo componente",
  category: "",
  group: "",
  installed: true,
  quantity: 1,
  notes: "",
  mass_kg: 0,
  mass_source: "estimated",
  displacement_type: "solid",
  volume_m3: 0,
  volume_source: "estimated",
  cg_m: [0, 0, 0],
} as const;

export function ConfigurationPage() {
  const configId = Number(useParams().configId);
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [water, setWater] = useWater();
  const [bgMin, setBgMin] = useBgMin();
  const [depth, setDepth] = useDepth();
  const { canEdit } = useAuth();
  const [libraryOpen, libraryHandlers] = useDisclosure(false);
  const [curveOf, setCurveOf] = useState<Component | null>(null);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [importOpen, importHandlers] = useDisclosure(false);
  const [auditOpen, auditHandlers] = useDisclosure(false);
  const [deriveOpen, deriveHandlers] = useDisclosure(false);
  const [testOpen, testHandlers] = useDisclosure(false);
  const [reportOpen, reportHandlers] = useDisclosure(false);

  const configKey = ["configuration", configId] as const;
  const config = useQuery({ queryKey: configKey, queryFn: () => api.configuration(configId) });
  const environments = useQuery({ queryKey: ["environments"], queryFn: api.environments });
  const rovId = config.data?.rov_id;
  const rov = useQuery({
    queryKey: ["rov", rovId],
    queryFn: () => api.rov(rovId!),
    enabled: rovId !== undefined,
  });
  const result = useQuery({
    queryKey: ["result", configId, water, bgMin, depth, config.data?.content_hash ?? null],
    queryFn: () => api.result(configId, water!, bgMin, depth),
    enabled: water !== null && (config.data?.components.length ?? 0) > 0,
    placeholderData: keepPreviousData,
    retry: false,
  });

  const uncertainty = useQuery({
    queryKey: ["uncertainty", configId, water, depth, config.data?.content_hash ?? null],
    queryFn: () => api.uncertainty(configId, water!, depth),
    enabled: water !== null && (config.data?.components.length ?? 0) > 0,
    placeholderData: keepPreviousData,
    retry: false,
  });

  const refresh = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: configKey });
    void queryClient.invalidateQueries({ queryKey: ["audit", configId] });
  }, [queryClient, configId]);

  const setConfig = useCallback(
    (update: (c: Configuration) => Configuration) => {
      queryClient.setQueryData<Configuration>(configKey, (old) => (old ? update(old) : old));
    },
    [queryClient, configId],
  );

  const patchComponent = useMutation({
    mutationFn: ({ id, patch }: { id: number; patch: ComponentPatch }) =>
      api.updateComponent(configId, id, patch),
    onSuccess: (updated) => {
      setConfig((c) => ({
        ...c,
        components: c.components.map((x) => (x.id === updated.id ? updated : x)),
      }));
      refresh();
    },
    onError: (e) => notifyError(e, "No se ha guardado el cambio"),
  });
  const onPatch = useCallback(
    (id: number, patch: ComponentPatch) => patchComponent.mutate({ id, patch }),
    [],
  );

  const createComponent = useMutation({
    mutationFn: () => api.createComponent(configId, { ...NEW_COMPONENT, cg_m: [0, 0, 0] }),
    onSuccess: (created) => {
      refresh();
      setSelectedId(created.id);
      notifyOk("Componente añadido al final de la tabla: edita sus celdas (doble clic).");
    },
    onError: (e) => notifyError(e),
  });

  const deleteComponent = useMutation({
    mutationFn: (c: Component) => api.deleteComponent(configId, c.id),
    onSuccess: () => {
      setSelectedId(null);
      refresh();
    },
    onError: (e) => notifyError(e),
  });
  const onDelete = useCallback(
    (c: Component) => {
      if (window.confirm(`¿Borrar «${c.name}»? Para quitarlo del cálculo sin perderlo, desmarca «instalado».`)) {
        deleteComponent.mutate(c);
      }
    },
    [],
  );

  const toCatalog = useMutation({
    mutationFn: (c: Component) => api.catalogFromComponent(configId, c.id),
    onSuccess: (item) => {
      void queryClient.invalidateQueries({ queryKey: ["catalog"] });
      notifyOk(`«${item.name}» guardado en el catálogo (Biblioteca).`);
    },
    onError: (e) => notifyError(e),
  });
  const onToCatalog = useCallback((c: Component) => toCatalog.mutate(c), []);
  const onCompression = useCallback((c: Component) => setCurveOf(c), []);

  const createLoad = useMutation({
    mutationFn: (body: ExternalLoadIn) => api.createLoad(configId, body),
    onSuccess: refresh,
    onError: (e) => notifyError(e),
  });
  const deleteLoad = useMutation({
    mutationFn: (l: ExternalLoad) => api.deleteLoad(configId, l.id),
    onSuccess: refresh,
    onError: (e) => notifyError(e),
  });

  const freeze = useMutation({
    mutationFn: () => api.freezeConfiguration(configId),
    onSuccess: (c) => {
      queryClient.setQueryData(configKey, c);
      refresh();
      notifyOk("Configuración congelada: ya no se puede modificar.");
    },
    onError: (e) => notifyError(e),
  });
  const remove = useMutation({
    mutationFn: () => api.deleteConfiguration(configId),
    onSuccess: () => {
      const rovId = config.data?.rov_id;
      void queryClient.invalidateQueries({ queryKey: ["rovs"] });
      navigate(rovId ? `/rovs/${rovId}` : "/");
    },
    onError: (e) => notifyError(e),
  });

  const contributions = useMemo(() => {
    const map = new Map<number, Contribution>();
    for (const c of result.data?.contributions ?? []) {
      if (c.component_id !== null) map.set(c.component_id, c);
    }
    return map;
  }, [result.data]);

  if (config.isLoading) return <Loader />;
  if (config.error) return <Alert color="red">{config.error.message}</Alert>;
  if (!config.data) return null;
  const data = config.data;
  const editable = data.status === "draft" && canEdit;

  return (
    <Stack gap="sm">
      <Breadcrumbs>
        <Anchor component={Link} to="/">
          ROV
        </Anchor>
        <Anchor component={Link} to={`/rovs/${data.rov_id}`}>
          {data.rov_code}
        </Anchor>
        <Text>{data.name}</Text>
      </Breadcrumbs>

      <Group justify="space-between" align="flex-start">
        <div>
          <Group gap="sm">
            <Title order={3}>{data.name}</Title>
            <StatusBadge status={data.status} />
          </Group>
          <Text size="sm" c="dimmed">
            {data.rov_name} · {data.components.length} componentes
            {data.parent_id && (
              <>
                {" · deriva de "}
                <Anchor component={Link} to={`/configurations/${data.parent_id}`} size="sm">
                  #{data.parent_id}
                </Anchor>
              </>
            )}
          </Text>
        </div>
        <Group gap="xs">
          {editable && (
            <>
              <Button size="xs" leftSection={<IconPlus size={14} />} variant="light" onClick={() => createComponent.mutate()}>
                Añadir componente
              </Button>
              <Button size="xs" leftSection={<IconBooks size={14} />} variant="light" onClick={libraryHandlers.open}>
                Añadir desde la biblioteca
              </Button>
              <Button size="xs" leftSection={<IconFileImport size={14} />} variant="light" onClick={importHandlers.open}>
                Importar
              </Button>
            </>
          )}
          <Menu position="bottom-end">
            <Menu.Target>
              <Button size="xs" leftSection={<IconDownload size={14} />} variant="default">
                Exportar
              </Button>
            </Menu.Target>
            <Menu.Dropdown>
              <Menu.Item component="a" href={api.exportUrl(configId, "xlsx")} download>
                Excel (.xlsx)
              </Menu.Item>
              <Menu.Item component="a" href={api.exportUrl(configId, "csv")} download>
                CSV
              </Menu.Item>
            </Menu.Dropdown>
          </Menu>
          <Button
            size="xs"
            leftSection={<IconScale size={14} />}
            variant="default"
            disabled={data.components.length === 0}
            component={Link}
            to={`/configurations/${configId}/solver`}
          >
            Solver
          </Button>
          <Button
            size="xs"
            leftSection={<IconRuler2 size={14} />}
            variant="default"
            disabled={data.components.length === 0}
            component={Link}
            to={`/configurations/${configId}/medir`}
          >
            Medir en taller
          </Button>
          {canEdit && (
            <Button
              size="xs"
              leftSection={<IconFlask size={14} />}
              variant="default"
              disabled={data.components.length === 0}
              onClick={testHandlers.open}
            >
              Registrar ensayo
            </Button>
          )}
          {canEdit && (
            <Button
              size="xs"
              leftSection={<IconFileText size={14} />}
              variant="default"
              disabled={data.components.length === 0 || water === null}
              onClick={reportHandlers.open}
            >
              Informe
            </Button>
          )}
          {data.parent_id && (
            <Button
              size="xs"
              leftSection={<IconArrowsDiff size={14} />}
              variant="default"
              component={Link}
              to={`/comparar?ids=${data.parent_id},${configId}`}
            >
              Comparar con la de origen
            </Button>
          )}
          {canEdit && (
            <Button size="xs" leftSection={<IconCopy size={14} />} variant="default" onClick={deriveHandlers.open}>
              Crear versión a partir de esta
            </Button>
          )}
          <Button size="xs" leftSection={<IconHistory size={14} />} variant="default" onClick={auditHandlers.open}>
            Historial
          </Button>
          {editable && (
            <Menu position="bottom-end">
              <Menu.Target>
                <Button size="xs" variant="default" px={6} aria-label="Más acciones">
                  <IconDots size={16} />
                </Button>
              </Menu.Target>
              <Menu.Dropdown>
                <Menu.Item
                  leftSection={<IconLock size={14} />}
                  disabled={data.components.length === 0}
                  onClick={() => {
                    if (window.confirm("Una configuración congelada no se puede modificar (sí derivar de ella). ¿Congelar?")) {
                      freeze.mutate();
                    }
                  }}
                >
                  Congelar
                </Menu.Item>
                <Menu.Item
                  color="red"
                  leftSection={<IconTrash size={14} />}
                  onClick={() => {
                    if (window.confirm(`¿Borrar la configuración «${data.name}» y sus componentes?`)) {
                      remove.mutate();
                    }
                  }}
                >
                  Borrar configuración
                </Menu.Item>
              </Menu.Dropdown>
            </Menu>
          )}
        </Group>
      </Group>

      <WaterBar
        environments={environments.data ?? []}
        water={water}
        onWater={setWater}
        bgMin={bgMin}
        onBgMin={setBgMin}
        depth={depth}
        onDepth={setDepth}
        workingDepth={rov.data?.working_depth_m ?? null}
      />

      {data.status === "frozen" && (
        <Alert color="gray" icon={<IconLock size={16} />} p="xs">
          Configuración congelada
          {data.frozen_at ? ` el ${new Date(data.frozen_at).toLocaleString("es-ES")}` : ""}. Para
          probar cambios, crea una versión a partir de esta.
        </Alert>
      )}

      <Grid gap="sm">
        <Grid.Col span={{ base: 12, xl: 8.5 }}>
          <Stack gap="sm">
            <Card withBorder p={0}>
              <ComponentGrid
                components={data.components}
                contributions={contributions}
                editable={editable}
                selectedId={selectedId}
                onSelect={setSelectedId}
                onPatch={onPatch}
                onDelete={onDelete}
                onCompression={onCompression}
                onToCatalog={canEdit ? onToCatalog : undefined}
              />
              <Text size="xs" c="dimmed" px="sm" py={4}>
                Doble clic para editar. Los valores admiten unidad: «250 g», «1,2 L», «173 cm³»,
                «-72 mm», «0,3 m». Sin unidad: kg, L y mm. CB vacío = igual que el CG.
              </Text>
            </Card>
            <RovViews
              components={data.components}
              contributions={contributions}
              result={result.data ?? null}
              selectedId={selectedId}
              onSelect={setSelectedId}
            />
            <Viewer3DCard
              config={data}
              result={result.data ?? null}
              water={water}
              selectedId={selectedId}
              onSelect={setSelectedId}
            />
            <SurfaceCard
              config={data}
              water={water}
              editable={editable}
              submergedAttitude={result.data?.attitude ?? null}
              onChanged={refresh}
            />
            <LoadsCard
              loads={data.external_loads}
              editable={editable}
              onCreate={(b) => createLoad.mutate(b)}
              onDelete={(l) => deleteLoad.mutate(l)}
            />
            <NotesCard config={data} onSaved={refresh} />
          </Stack>
        </Grid.Col>
        <Grid.Col span={{ base: 12, xl: 3.5 }}>
          <Stack gap="sm">
            {water === null && (
              <Alert color="orange">Elige el agua (arriba) para calcular: la densidad cambia el resultado.</Alert>
            )}
            {data.components.length === 0 && (
              <Alert color="blue">Añade componentes o importa un CSV para ver el resultado.</Alert>
            )}
            {result.error && <Alert color="red">{result.error.message}</Alert>}
            {result.data && <ResultsPanel result={result.data} uncertainty={uncertainty.data ?? null} />}
            {uncertainty.data && (
              <UncertaintyCard
                uncertainty={uncertainty.data}
                selectedId={selectedId}
                onSelect={setSelectedId}
                measureUrl={`/configurations/${configId}/medir`}
              />
            )}
            {result.data && (
              <TrimTable result={result.data} selectedId={selectedId} onSelect={setSelectedId} />
            )}
          </Stack>
        </Grid.Col>
      </Grid>

      <ImportDialog
        configId={configId}
        hasComponents={data.components.length > 0}
        water={water}
        opened={importOpen}
        onClose={importHandlers.close}
        onImported={(c) => {
          queryClient.setQueryData(configKey, c);
          refresh();
          notifyOk(`Importados ${c.components.length} componentes.`);
        }}
      />
      <AuditDrawer configId={configId} opened={auditOpen} onClose={auditHandlers.close} />
      <LibraryModal
        opened={libraryOpen}
        onClose={libraryHandlers.close}
        configId={configId}
        onAdded={(cs) => {
          refresh();
          if (cs.length === 1) setSelectedId(cs[0]!.id);
        }}
      />
      <CompressionModal
        opened={curveOf !== null}
        onClose={() => setCurveOf(null)}
        title={`Curva de compresión · ${curveOf?.name ?? ""}`}
        curve={curveOf?.compression as [number, number][] | null | undefined}
        readOnly={!editable}
        onSave={(curve) =>
          patchComponent.mutateAsync({ id: curveOf!.id, patch: { compression: curve } })
        }
      />
      <DeriveModal config={data} opened={deriveOpen} onClose={deriveHandlers.close} />
      {water !== null && (
        <ReportModal
          opened={reportOpen}
          onClose={reportHandlers.close}
          defaultTitle={`${data.rov_code} · ${data.name}`}
          description={`Resultado de «${data.name}» con ${waterName(water, environments.data ?? [])}${
            depth > 0 ? ` a ${fmt(depth, 0)} m de profundidad` : ""
          }${
            bgMin !== null ? ` y BG mínimo de ${bgMin} mm` : ""
          }: actitud, centros, incertidumbre, vistas y tabla de componentes.`}
          willFreeze={data.status === "draft" ? [data.name] : []}
          onCreate={(title, notes) =>
            api.configurationReport(configId, {
              title,
              notes,
              bg_min_mm: bgMin,
              depth_m: depth,
              ...waterBody(water),
            })
          }
        />
      )}
      <SessionModal
        opened={testOpen}
        onClose={testHandlers.close}
        title="Registrar ensayo"
        submitLabel="Crear ensayo"
        warning={
          data.status === "draft"
            ? "La configuración se congelará: lo ensayado no puede cambiar. Para probar cambios después, crea una versión a partir de ella."
            : undefined
        }
        onSubmit={(body) =>
          api.createTestSession(configId, body).then((s) => {
            testHandlers.close();
            refresh();
            void queryClient.invalidateQueries({ queryKey: ["rov-tests"] });
            navigate(`/ensayos/${s.id}`);
          })
        }
      />
    </Stack>
  );
}

function NotesCard({ config, onSaved }: { config: Configuration; onSaved: () => void }) {
  const [notes, setNotes] = useState(config.notes);
  const { canEdit } = useAuth();
  const save = useMutation({
    mutationFn: () => api.updateConfiguration(config.id, { notes }),
    onSuccess: onSaved,
    onError: (e) => notifyError(e),
  });
  return (
    <Card withBorder p="sm">
      <Textarea
        label="Notas de la configuración"
        description="Hipótesis, datos pendientes, qué se cambió respecto a la anterior…"
        autosize
        minRows={2}
        value={notes}
        readOnly={!canEdit}
        onChange={(e) => setNotes(e.currentTarget.value)}
        onBlur={() => notes !== config.notes && save.mutate()}
      />
    </Card>
  );
}

function DeriveModal(props: { config: Configuration; opened: boolean; onClose: () => void }) {
  const [name, setName] = useState("");
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const derive = useMutation({
    mutationFn: () => api.deriveConfiguration(props.config.id, { name: name.trim() }),
    onSuccess: (child) => {
      void queryClient.invalidateQueries({ queryKey: ["rov", props.config.rov_id] });
      void queryClient.invalidateQueries({ queryKey: ["rovs"] });
      props.onClose();
      setName("");
      navigate(`/configurations/${child.id}`);
    },
    onError: (e) => notifyError(e),
  });
  return (
    <Modal opened={props.opened} onClose={props.onClose} title="Crear versión a partir de esta">
      <Stack>
        <Text size="sm">
          Copia todos los componentes y cargas de «{props.config.name}» en una configuración nueva, en
          borrador. Úsala para probar cambios (más espuma, mover la batería…) sin tocar la original.
        </Text>
        <TextInput
          label="Nombre"
          placeholder="p. ej. +0,3 L de espuma a popa"
          value={name}
          onChange={(e) => setName(e.currentTarget.value)}
          data-autofocus
        />
        <Group justify="flex-end">
          <Button disabled={!name.trim()} loading={derive.isPending} onClick={() => derive.mutate()}>
            Crear
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
