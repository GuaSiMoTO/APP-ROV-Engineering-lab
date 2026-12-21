import { Badge, Code, Drawer, Group, Loader, Stack, Text, Timeline } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";

import { api, type AuditEvent } from "../api/client";

const dateFmt = new Intl.DateTimeFormat("es-ES", { dateStyle: "short", timeStyle: "medium" });

const ACTION_LABEL: Record<string, string> = {
  create: "creado",
  update: "cambiado",
  delete: "borrado",
  derive: "creada a partir de otra",
  freeze: "congelada",
  import: "importación",
};

const ENTITY_LABEL: Record<string, string> = {
  configuration: "Configuración",
  component: "Componente",
  external_load: "Carga externa",
  rov: "ROV",
};

function describe(event: AuditEvent): string {
  const d = event.diff as Record<string, unknown>;
  if (event.action === "import") {
    return `${String(d.components)} componentes desde ${String(d.filename ?? "CSV")} (${d.mode === "append" ? "añadidos" : "sustituyendo"})`;
  }
  if (typeof d._subject === "string") return d._subject;
  if (typeof d.name === "string") return d.name;
  return "";
}

function Changes({ diff }: { diff: Record<string, unknown> }) {
  const entries = Object.entries(diff).filter(
    ([, v]) => Array.isArray(v) && v.length === 2,
  ) as [string, [unknown, unknown]][];
  if (!entries.length) return null;
  return (
    <Stack gap={0}>
      {entries.map(([k, [before, after]]) => (
        <Text key={k} size="xs">
          <Code>{k}</Code>: {JSON.stringify(before)} → {JSON.stringify(after)}
        </Text>
      ))}
    </Stack>
  );
}

export function AuditDrawer(props: { configId: number; opened: boolean; onClose: () => void }) {
  const audit = useQuery({
    queryKey: ["audit", props.configId],
    queryFn: () => api.audit(props.configId),
    enabled: props.opened,
  });
  return (
    <Drawer opened={props.opened} onClose={props.onClose} title="Historial de cambios" position="right" size="lg">
      {audit.isLoading && <Loader />}
      {audit.data && (
        <Timeline bulletSize={14} lineWidth={2}>
          {audit.data.map((e) => (
            <Timeline.Item
              key={e.id}
              title={
                <Group gap={6}>
                  <Badge size="xs" variant="light">
                    {ENTITY_LABEL[e.entity] ?? e.entity}
                  </Badge>
                  <Text size="sm" fw={500}>
                    {ACTION_LABEL[e.action] ?? e.action}
                  </Text>
                  <Text size="sm">{describe(e)}</Text>
                </Group>
              }
            >
              <Text size="xs" c="dimmed">
                {dateFmt.format(new Date(e.at))} · {e.user}
              </Text>
              {e.action === "update" && <Changes diff={e.diff as Record<string, unknown>} />}
            </Timeline.Item>
          ))}
        </Timeline>
      )}
    </Drawer>
  );
}
