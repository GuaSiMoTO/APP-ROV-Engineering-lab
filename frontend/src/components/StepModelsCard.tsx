// Tarjeta «Modelos CAD (STEP)» de la página del ROV (incremento 11): subir el ensamblaje y
// ver en qué punto está cada uno (leyéndose, reglas pendientes, generado…).
import { Anchor, Badge, Button, Card, FileButton, Group, Progress, Table, Text, Title } from "@mantine/core";
import { IconUpload } from "@tabler/icons-react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router";

import { api, type StepModelSummary } from "../api/client";
import { useAuth } from "../lib/auth";
import { notifyError } from "../lib/notify";
import { fmt } from "../lib/units";

const dateFmt = new Intl.DateTimeFormat("es-ES", { dateStyle: "short", timeStyle: "short" });

export function stepStatus(s: StepModelSummary): { label: string; color: string } {
  const job = s.job;
  if (job && (job.state === "queued" || job.state === "running")) {
    return { label: job.kind === "analyze" ? "leyendo el STEP…" : "generando…", color: "blue" };
  }
  if (!s.analyzed) {
    return job?.state === "error"
      ? { label: "no se ha podido leer", color: "red" }
      : { label: "sin leer", color: "gray" };
  }
  if (s.result_ok) {
    return s.result_current
      ? { label: "componentes generados", color: "green" }
      : { label: "reglas cambiadas: vuelve a generar", color: "orange" };
  }
  return { label: "completa las reglas", color: "yellow" };
}

export function StepModelsCard({ rovId }: { rovId: number }) {
  const { canEdit } = useAuth();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [uploading, setUploading] = useState<{ name: string; fraction: number } | null>(null);
  const list = useQuery({
    queryKey: ["step-models", rovId],
    queryFn: () => api.stepModels(rovId),
    refetchInterval: (q) =>
      q.state.data?.some((s) => s.job && (s.job.state === "queued" || s.job.state === "running"))
        ? 2000
        : false,
  });

  const upload = async (file: File | null) => {
    if (!file) return;
    setUploading({ name: file.name, fraction: 0 });
    try {
      const step = await api.uploadStep(rovId, file, (fraction) => setUploading({ name: file.name, fraction }));
      void queryClient.invalidateQueries({ queryKey: ["step-models", rovId] });
      void queryClient.invalidateQueries({ queryKey: ["timeline", rovId] });
      navigate(`/step/${step.id}`);
    } catch (e) {
      notifyError(e, "No se ha podido subir el STEP");
    } finally {
      setUploading(null);
    }
  };

  const rows = list.data ?? [];
  return (
    <Card withBorder p={0}>
      <Group justify="space-between" p="sm" align="flex-start">
        <div>
          <Title order={5}>Modelos CAD (STEP)</Title>
          <Text size="xs" c="dimmed" maw={700}>
            Sube el ensamblaje exportado de SolidWorks a STEP. Se leen sus piezas, completas las
            reglas (material, masa y tipo de cada una) y se generan los componentes con sus formas
            y la malla del CAD para el 3D, sin usar la línea de comandos.
          </Text>
        </div>
        {canEdit && (
          <FileButton onChange={(f) => void upload(f)} accept=".step,.stp,.STEP,.STP">
            {(props) => (
              <Button {...props} variant="light" leftSection={<IconUpload size={16} />} disabled={!!uploading}>
                Subir STEP
              </Button>
            )}
          </FileButton>
        )}
      </Group>
      {uploading && (
        <div style={{ padding: "0 var(--mantine-spacing-sm) var(--mantine-spacing-sm)" }}>
          <Text size="xs" mb={4}>
            Subiendo {uploading.name}… {fmt(uploading.fraction * 100, 0)} %
          </Text>
          <Progress value={uploading.fraction * 100} animated />
        </div>
      )}
      {rows.length > 0 && (
        <Table highlightOnHover verticalSpacing="xs">
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Fichero</Table.Th>
              <Table.Th>Estado</Table.Th>
              <Table.Th>Componentes</Table.Th>
              <Table.Th>Tamaño</Table.Th>
              <Table.Th w={150}>Subido</Table.Th>
              <Table.Th>Por</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {rows.map((s) => {
              const status = stepStatus(s);
              return (
                <Table.Tr key={s.id}>
                  <Table.Td>
                    <Anchor component={Link} to={`/step/${s.id}`} fw={600}>
                      {s.filename}
                    </Anchor>
                  </Table.Td>
                  <Table.Td>
                    <Badge color={status.color} variant="light">
                      {status.label}
                    </Badge>
                  </Table.Td>
                  <Table.Td>{s.components ?? "—"}</Table.Td>
                  <Table.Td className="num">{fmt(s.size_bytes / 1e6, 1)} MB</Table.Td>
                  <Table.Td>{dateFmt.format(new Date(s.uploaded_at))}</Table.Td>
                  <Table.Td>{s.uploaded_by}</Table.Td>
                </Table.Tr>
              );
            })}
          </Table.Tbody>
        </Table>
      )}
    </Card>
  );
}
