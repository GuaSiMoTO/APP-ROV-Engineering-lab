// Copias de seguridad (página «Usuarios y copias», solo administradores). Desde el
// incremento 15, además de hacer una copia: descargar cualquiera, descargar todos los datos en
// un .zip (base de datos y adjuntos), subir una copia (.db o .zip) y restaurarla sin parar el
// servidor. Antes de restaurar se guarda el estado actual («Antes de restaurar»).
import {
  ActionIcon,
  Alert,
  Button,
  Checkbox,
  FileButton,
  Group,
  Loader,
  Modal,
  Progress,
  Stack,
  Table,
  Text,
  Title,
  Tooltip,
} from "@mantine/core";
import { IconDownload, IconFileZip, IconRestore, IconUpload } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, type S } from "../api/client";
import { notifyError, notifyOk } from "../lib/notify";

type Backup = S["BackupOut"];

const BACKUP_KIND: Record<string, string> = {
  diaria: "Diaria",
  manual: "Manual",
  "antes-de-migrar": "Antes de actualizar",
  "antes-de-restaurar": "Antes de restaurar",
  subida: "Subida",
};

const when = (b: Backup) => new Date(b.taken_at).toLocaleString("es-ES");
const size = (bytes: number) =>
  bytes >= 1024 * 1024
    ? `${(bytes / 1024 / 1024).toLocaleString("es-ES", { maximumFractionDigits: 1 })} MB`
    : `${(bytes / 1024).toLocaleString("es-ES", { maximumFractionDigits: 0 })} KB`;

export function BackupsSection() {
  const queryClient = useQueryClient();
  const status = useQuery({ queryKey: ["backups"], queryFn: api.backupStatus });
  const [restoring, setRestoring] = useState<Backup | null>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [uploaded, setUploaded] = useState<S["UploadOut"] | null>(null);
  const now = useMutation({
    mutationFn: api.backupNow,
    onSuccess: (b) => {
      notifyOk(`Copia creada y verificada: ${b.name}`);
      void queryClient.invalidateQueries({ queryKey: ["backups"] });
    },
    onError: (e) => notifyError(e),
  });
  const upload = useMutation({
    mutationFn: (file: File) => api.uploadBackup(file, setProgress),
    onSuccess: (out) => {
      setUploaded(out);
      void queryClient.invalidateQueries({ queryKey: ["backups"] });
    },
    onError: (e) => notifyError(e),
    onSettled: () => setProgress(null),
  });
  if (status.isLoading) return <Loader size="sm" />;
  if (status.error) return <Alert color="red">{status.error.message}</Alert>;
  const data = status.data!;
  const lastDaily = data.backups.find((b) => b.kind === "diaria");
  const stale = lastDaily && Date.now() - new Date(lastDaily.taken_at).getTime() > 2 * 86_400_000;
  return (
    <Stack gap="xs" mt="lg" className="backups">
      <Group justify="space-between">
        <Title order={4}>Copias de seguridad</Title>
        <Group gap="xs">
          {data.automatic && (
            <Button size="xs" variant="light" loading={now.isPending} onClick={() => now.mutate()}>
              Hacer una copia ahora
            </Button>
          )}
          <Tooltip
            label="La base de datos y los adjuntos (STEP, formas, fotos, informes) en un .zip: para guardarla fuera o llevarla a otro PC"
            multiline
            w={280}
          >
            <Button
              size="xs"
              variant="default"
              component="a"
              href={api.exportZipUrl}
              download
              leftSection={<IconFileZip size={14} />}
            >
              Descargar todo (.zip)
            </Button>
          </Tooltip>
          {data.automatic && (
            <FileButton accept=".db,.zip" onChange={(f) => f && upload.mutate(f)}>
              {(props) => (
                <Button
                  {...props}
                  size="xs"
                  variant="default"
                  leftSection={<IconUpload size={14} />}
                  loading={upload.isPending}
                >
                  Subir una copia
                </Button>
              )}
            </FileButton>
          )}
        </Group>
      </Group>
      {progress !== null && <Progress value={progress * 100} size="sm" animated />}
      {!data.automatic ? (
        <Alert color="orange" p="xs">
          Este servidor no hace copias automáticas (arrancado sin carpeta de copias o con --sin-copias): solo se
          puede descargar todo en un .zip.
        </Alert>
      ) : (
        <Text size="sm" c="dimmed">
          Una copia diaria en {data.directory}
          {data.mirror_dir ? `, duplicada en ${data.mirror_dir}` : " (sin copia en otra unidad)"}. Se guardan las 30
          últimas y una por mes. Cualquiera se puede descargar o restaurar desde aquí; antes de restaurar se guarda el
          estado actual, así que siempre se puede deshacer.
        </Text>
      )}
      {stale && (
        <Alert color="red" p="xs">
          La última copia diaria tiene más de dos días: revisa el registro del servicio.
        </Alert>
      )}
      {uploaded && (
        <Alert
          color={uploaded.attachments_missing ? "orange" : "teal"}
          p="xs"
          withCloseButton
          onClose={() => setUploaded(null)}
          title={`Copia subida y comprobada: ${uploaded.backup.name}`}
        >
          <Stack gap={4}>
            <Text size="xs">
              {uploaded.schema_revision === uploaded.current_schema
                ? "Es de esta versión de la aplicación."
                : `Es de una versión anterior (esquema ${uploaded.schema_revision ?? "sin versión"}): se actualizará al restaurarla.`}
              {uploaded.attachments_added > 0 && ` Traía ${uploaded.attachments_added} adjuntos.`}
              {uploaded.attachments_missing > 0 &&
                ` Le faltan ${uploaded.attachments_missing} adjuntos (STEP, formas o fotos): esos ficheros no se verán. Sube mejor el .zip de «Descargar todo».`}
            </Text>
            <Group>
              <Button
                size="compact-xs"
                leftSection={<IconRestore size={12} />}
                onClick={() => setRestoring(uploaded.backup)}
              >
                Restaurar esta copia
              </Button>
            </Group>
          </Stack>
        </Alert>
      )}
      {data.backups.length > 0 && (
        <Table striped fz="sm">
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Fecha</Table.Th>
              <Table.Th>Tipo</Table.Th>
              <Table.Th ta="right">Tamaño</Table.Th>
              <Table.Th>Fichero</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {data.backups.slice(0, 15).map((b) => (
              <Table.Tr key={b.name}>
                <Table.Td>{when(b)}</Table.Td>
                <Table.Td>{BACKUP_KIND[b.kind] ?? b.kind}</Table.Td>
                <Table.Td ta="right">{size(b.size_bytes)}</Table.Td>
                <Table.Td>
                  <Text size="xs" c="dimmed">
                    {b.name}
                  </Text>
                </Table.Td>
                <Table.Td>
                  <Group gap={4} wrap="nowrap" justify="flex-end">
                    <Tooltip label="Descargar (.db)">
                      <ActionIcon
                        variant="subtle"
                        color="gray"
                        component="a"
                        href={api.backupDownloadUrl(b.name)}
                        download
                        aria-label={`Descargar ${b.name}`}
                      >
                        <IconDownload size={14} />
                      </ActionIcon>
                    </Tooltip>
                    <Button
                      size="compact-xs"
                      variant="subtle"
                      leftSection={<IconRestore size={12} />}
                      onClick={() => setRestoring(b)}
                    >
                      Restaurar
                    </Button>
                  </Group>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
      <Text size="xs" c="dimmed">
        Esquema de la base de datos: {data.schema_revision ?? "sin versión"}
      </Text>
      <RestoreModal backup={restoring} onClose={() => setRestoring(null)} />
    </Stack>
  );
}

function RestoreModal(props: { backup: Backup | null; onClose: () => void }) {
  const [agree, setAgree] = useState(false);
  const restore = useMutation({
    mutationFn: (name: string) => api.restoreBackup(name),
    onError: (e) => notifyError(e),
  });
  const b = props.backup;
  const done = restore.data;
  const close = () => {
    if (restore.isPending) return;
    if (done) {
      // Todos los datos han cambiado: se vuelve a cargar la aplicación desde cero.
      window.location.assign(done.relogin ? "/" : "/usuarios");
      return;
    }
    setAgree(false);
    restore.reset();
    props.onClose();
  };
  return (
    <Modal opened={b !== null} onClose={close} title="Restaurar una copia de seguridad" size="lg">
      {b && !done && (
        <Stack gap="sm">
          <Text size="sm">
            Se sustituyen <b>todos los datos</b> (ROV, configuraciones, ensayos, informes, preguntas y usuarios) por los
            de la copia del <b>{when(b)}</b> ({BACKUP_KIND[b.kind] ?? b.kind}, {b.name}).
          </Text>
          <Text size="sm">
            Antes se guarda una copia del estado actual («Antes de restaurar»): para deshacerlo, restaura esa. Mientras
            dura, unos segundos, los demás usuarios verán «en mantenimiento». Si tu usuario no está en la copia, tendrás
            que volver a entrar.
          </Text>
          <Checkbox
            label="Entiendo que se sustituyen todos los datos por los de la copia"
            checked={agree}
            onChange={(e) => setAgree(e.currentTarget.checked)}
          />
          <Group justify="flex-end">
            <Button variant="default" onClick={close} disabled={restore.isPending}>
              Cancelar
            </Button>
            <Button
              color="red"
              leftSection={<IconRestore size={14} />}
              disabled={!agree}
              loading={restore.isPending}
              onClick={() => restore.mutate(b.name)}
            >
              Restaurar
            </Button>
          </Group>
        </Stack>
      )}
      {done && (
        <Stack gap="sm">
          <Alert color="teal" title="Copia restaurada">
            <Stack gap={4}>
              <Text size="sm">Los datos son ahora los de {done.restored}.</Text>
              {done.safety && (
                <Text size="sm">
                  El estado anterior quedó en {done.safety.name} («Antes de restaurar»): para deshacerlo, restaura esa.
                </Text>
              )}
              {done.schema_from !== done.schema_to && (
                <Text size="sm">
                  La copia era de una versión anterior: se ha actualizado del esquema {done.schema_from ?? "sin versión"} al{" "}
                  {done.schema_to}.
                </Text>
              )}
              {done.attachments_recovered > 0 && (
                <Text size="sm">Se han recuperado {done.attachments_recovered} adjuntos de las copias.</Text>
              )}
            </Stack>
          </Alert>
          {done.attachments_missing > 0 && (
            <Alert color="orange">
              Faltan {done.attachments_missing} adjuntos (STEP, formas o fotos) que la copia usa: esos ficheros no se
              verán.
            </Alert>
          )}
          {done.relogin && (
            <Alert color="orange">Tu usuario no está en la copia: tendrás que volver a entrar.</Alert>
          )}
          <Group justify="flex-end">
            <Button onClick={close}>Volver a cargar la aplicación</Button>
          </Group>
        </Stack>
      )}
    </Modal>
  );
}
