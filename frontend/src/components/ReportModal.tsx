import { Alert, Button, Group, Modal, Stack, Text, TextInput, Textarea } from "@mantine/core";
import { IconLock } from "@tabler/icons-react";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router";

import type { Report } from "../api/client";
import { notifyError, notifyOk } from "../lib/notify";

/** Pide título y notas, genera el informe y abre su página. */
export function ReportModal(props: {
  opened: boolean;
  onClose: () => void;
  defaultTitle: string;
  /** Qué incluye el informe (agua, tolerancias…), para que se vea antes de generarlo. */
  description: string;
  /** Configuraciones en borrador que quedarán congeladas. */
  willFreeze?: string[];
  onCreate: (title: string, notes: string) => Promise<Report>;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [title, setTitle] = useState(props.defaultTitle);
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (props.opened) {
      setTitle(props.defaultTitle);
      setNotes("");
    }
  }, [props.opened, props.defaultTitle]);
  const freeze = props.willFreeze ?? [];
  return (
    <Modal opened={props.opened} onClose={props.onClose} title="Generar informe" size="lg">
      <Stack gap="xs">
        <Text size="sm">{props.description}</Text>
        <Text size="xs" c="dimmed">
          El informe guarda una copia de todas las entradas y de los resultados: dentro de meses se
          verá igual y se podrá comprobar que el cálculo da los mismos números.
        </Text>
        {freeze.length > 0 && (
          <Alert color="yellow" icon={<IconLock size={16} />} p="xs">
            {freeze.length === 1 ? "Se congelará la configuración " : "Se congelarán las configuraciones "}
            {freeze.map((n) => `«${n}»`).join(", ")}: lo que usa un informe no puede cambiar. Para
            seguir modificándola, crea una versión a partir de ella.
          </Alert>
        )}
        <TextInput label="Título" value={title} onChange={(e) => setTitle(e.currentTarget.value)} data-autofocus />
        <Textarea
          label="Notas"
          description="Contexto, conclusiones o decisiones (aparecen en el informe)"
          autosize
          minRows={3}
          value={notes}
          onChange={(e) => setNotes(e.currentTarget.value)}
        />
        <Group justify="flex-end">
          <Button
            disabled={!title.trim()}
            loading={busy}
            onClick={() => {
              setBusy(true);
              props
                .onCreate(title.trim(), notes)
                .then((r) => {
                  void queryClient.invalidateQueries({ queryKey: ["rov-reports"] });
                  void queryClient.invalidateQueries({ queryKey: ["timeline"] });
                  void queryClient.invalidateQueries({ queryKey: ["configuration"] });
                  notifyOk(`Informe «${r.title}» generado.`);
                  props.onClose();
                  navigate(`/informes/${r.id}`);
                })
                .catch((e: unknown) => notifyError(e))
                .finally(() => setBusy(false));
            }}
          >
            Generar
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
