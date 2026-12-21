import {
  Alert,
  Anchor,
  Button,
  FileButton,
  Group,
  List,
  Modal,
  Radio,
  ScrollArea,
  Stack,
  Table,
  Text,
} from "@mantine/core";
import { IconFileImport } from "@tabler/icons-react";
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import { api, type Configuration, type ImportPreview, type WaterChoice } from "../api/client";
import { SOURCE_LABEL, TYPE_LABEL } from "../lib/labels";
import { notifyError } from "../lib/notify";
import { fmt, fmtQ } from "../lib/units";

interface Props {
  configId: number;
  hasComponents: boolean;
  water: WaterChoice | null;
  opened: boolean;
  onClose: () => void;
  onImported: (config: Configuration) => void;
}

export function ImportDialog(props: Props) {
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [mode, setMode] = useState<"replace" | "append">("replace");

  const previewMutation = useMutation({
    mutationFn: (f: File) => api.importPreview(props.configId, f, props.water ?? { rho: 998.2 }),
    onSuccess: setPreview,
    onError: (e) => notifyError(e),
  });
  const apply = useMutation({
    mutationFn: () => api.importApply(props.configId, file!, mode),
    onSuccess: (config) => {
      props.onImported(config);
      close();
    },
    onError: (e) => notifyError(e),
  });

  function close() {
    setFile(null);
    setPreview(null);
    setMode("replace");
    props.onClose();
  }

  function choose(f: File | null) {
    setFile(f);
    setPreview(null);
    if (f) previewMutation.mutate(f);
  }

  const errors = preview?.issues.filter((i) => i.level === "error") ?? [];
  const warnings = preview?.issues.filter((i) => i.level !== "error") ?? [];
  const r = preview?.result;

  return (
    <Modal opened={props.opened} onClose={close} title="Importar componentes desde CSV o Excel" size="xl">
      <Stack>
        <Text size="sm">
          El fichero debe seguir la plantilla:{" "}
          <Anchor href={api.templateUrl("xlsx")} download>
            Excel
          </Anchor>{" "}
          o{" "}
          <Anchor href={api.templateUrl("csv")} download>
            CSV
          </Anchor>{" "}
          (unidades entre corchetes en la cabecera; en CSV, separador «;» y decimales con coma o
          punto). En Excel se lee la hoja «Componentes». El CSV que genera{" "}
          <code>rovlab importar-step</code> desde un STEP también vale.
        </Text>
        <Group>
          <FileButton onChange={choose} accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet">
            {(p) => (
              <Button {...p} leftSection={<IconFileImport size={16} />} variant="light">
                Elegir fichero…
              </Button>
            )}
          </FileButton>
          {file && <Text size="sm">{file.name}</Text>}
        </Group>

        {previewMutation.isPending && <Text size="sm">Leyendo…</Text>}

        {preview && errors.length > 0 && (
          <Alert color="red" title="No se puede importar">
            <List size="sm">
              {errors.map((e, i) => (
                <List.Item key={i}>
                  {e.line ? `Fila ${e.line}: ` : ""}
                  {e.message}
                </List.Item>
              ))}
            </List>
          </Alert>
        )}
        {preview && warnings.length > 0 && (
          <Alert color="orange" title="Avisos">
            <List size="sm">
              {warnings.map((e, i) => (
                <List.Item key={i}>
                  {e.line ? `Fila ${e.line}: ` : ""}
                  {e.message}
                </List.Item>
              ))}
            </List>
          </Alert>
        )}

        {preview?.ok && (
          <>
            <Text size="sm">
              <b>{preview.components.length}</b> componentes
              {preview.external_loads.length > 0 && (
                <>
                  {" "}
                  y <b>{preview.external_loads.length}</b> cargas externas
                </>
              )}
              {r && (
                <>
                  {" "}
                  · flotabilidad neta <b>{fmt(r.net_buoyancy_kg, 3, { sign: true })} kg</b>
                  {r.attitude &&
                    ` · proa ${r.attitude.bow_up_deg >= 0 ? "arriba" : "abajo"} ${fmt(Math.abs(r.attitude.bow_up_deg), 1)}°`}
                </>
              )}
            </Text>
            <ScrollArea h={260}>
              <Table striped withTableBorder fz="xs" className="num">
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>Componente</Table.Th>
                    <Table.Th>Tipo</Table.Th>
                    <Table.Th ta="right">Cant.</Table.Th>
                    <Table.Th ta="right">Masa kg</Table.Th>
                    <Table.Th>Fuente</Table.Th>
                    <Table.Th ta="right">Vol. L</Table.Th>
                    <Table.Th ta="right">CG x, y, z [mm]</Table.Th>
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {preview.components.map((c, i) => (
                    <Table.Tr key={i} style={c.installed ? undefined : { opacity: 0.5 }}>
                      <Table.Td>{c.name}</Table.Td>
                      <Table.Td>{TYPE_LABEL[c.displacement_type]}</Table.Td>
                      <Table.Td ta="right">{c.quantity}</Table.Td>
                      <Table.Td ta="right">{fmt(c.mass_kg, 3)}</Table.Td>
                      <Table.Td>{SOURCE_LABEL[c.mass_source]}</Table.Td>
                      <Table.Td ta="right">{fmtQ(c.volume_m3, "volume", 3)}</Table.Td>
                      <Table.Td ta="right">{c.cg_m.map((v) => fmt(v * 1000, 0)).join("; ")}</Table.Td>
                    </Table.Tr>
                  ))}
                </Table.Tbody>
              </Table>
            </ScrollArea>
            {props.hasComponents && (
              <Radio.Group value={mode} onChange={(v) => setMode(v as "replace" | "append")}>
                <Group>
                  <Radio value="replace" label="Sustituir los componentes actuales" />
                  <Radio value="append" label="Añadirlos a los actuales" />
                </Group>
              </Radio.Group>
            )}
          </>
        )}

        <Group justify="flex-end">
          <Button variant="default" onClick={close}>
            Cancelar
          </Button>
          <Button disabled={!preview?.ok} loading={apply.isPending} onClick={() => apply.mutate()}>
            Importar
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
