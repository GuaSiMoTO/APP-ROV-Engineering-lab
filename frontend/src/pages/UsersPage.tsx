import {
  Alert,
  Badge,
  Button,
  Group,
  Loader,
  Modal,
  PasswordInput,
  Select,
  Stack,
  Switch,
  Table,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { useForm } from "@mantine/form";
import { useDisclosure } from "@mantine/hooks";
import { IconKey, IconPlus } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, type Role, type User } from "../api/client";
import { MIN_PASSWORD, useAuth } from "../lib/auth";
import { notifyError, notifyOk } from "../lib/notify";

export const ROLE_LABEL: Record<Role, string> = {
  admin: "Administrador",
  editor: "Editor",
  viewer: "Solo consulta",
};
const ROLE_OPTIONS = (Object.keys(ROLE_LABEL) as Role[]).map((r) => ({ value: r, label: ROLE_LABEL[r] }));

export function UsersPage() {
  const { isAdmin, user: me } = useAuth();
  const queryClient = useQueryClient();
  const users = useQuery({ queryKey: ["users"], queryFn: api.users, enabled: isAdmin });
  const [addOpen, addHandlers] = useDisclosure(false);
  const [passwordFor, setPasswordFor] = useState<User | null>(null);

  const update = useMutation({
    mutationFn: ({ id, body }: { id: number; body: Parameters<typeof api.updateUser>[1] }) =>
      api.updateUser(id, body),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["users"] }),
    onError: (e) => notifyError(e),
  });

  if (!isAdmin) return <Alert color="orange">Solo un administrador puede gestionar usuarios.</Alert>;
  if (users.isLoading) return <Loader />;
  if (users.error) return <Alert color="red">{users.error.message}</Alert>;

  return (
    <Stack maw={900}>
      <Group justify="space-between">
        <Title order={3}>Usuarios</Title>
        <Button leftSection={<IconPlus size={16} />} onClick={addHandlers.open}>
          Nuevo usuario
        </Button>
      </Group>
      <Text size="sm" c="dimmed">
        Editor: crea y modifica ROV, configuraciones y componentes. Solo consulta: ve y exporta,
        pero no cambia nada. Administrador: además gestiona usuarios.
      </Text>
      <Table striped>
        <Table.Thead>
          <Table.Tr>
            <Table.Th>Usuario</Table.Th>
            <Table.Th>Nombre</Table.Th>
            <Table.Th>Rol</Table.Th>
            <Table.Th>Activo</Table.Th>
            <Table.Th>Último acceso</Table.Th>
            <Table.Th />
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {users.data?.map((u) => (
            <Table.Tr key={u.id}>
              <Table.Td>
                {u.username} {u.id === me.id && <Badge size="xs" variant="light">tú</Badge>}
              </Table.Td>
              <Table.Td>{u.display_name}</Table.Td>
              <Table.Td>
                <Select
                  size="xs"
                  w={150}
                  data={ROLE_OPTIONS}
                  value={u.role}
                  allowDeselect={false}
                  onChange={(v) => v && update.mutate({ id: u.id, body: { role: v as Role } })}
                />
              </Table.Td>
              <Table.Td>
                <Switch
                  checked={u.active}
                  onChange={(e) => update.mutate({ id: u.id, body: { active: e.currentTarget.checked } })}
                />
              </Table.Td>
              <Table.Td>
                <Text size="sm">
                  {u.last_login_at ? new Date(u.last_login_at).toLocaleString("es-ES") : "—"}
                </Text>
              </Table.Td>
              <Table.Td>
                <Button size="xs" variant="subtle" leftSection={<IconKey size={14} />} onClick={() => setPasswordFor(u)}>
                  Contraseña
                </Button>
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
      <BackupsSection />
      <NewUserModal opened={addOpen} onClose={addHandlers.close} />
      <PasswordModal
        title={passwordFor ? `Nueva contraseña para «${passwordFor.username}»` : ""}
        opened={passwordFor !== null}
        onClose={() => setPasswordFor(null)}
        onSubmit={(password) =>
          api.updateUser(passwordFor!.id, { password }).then(() => {
            notifyOk("Contraseña cambiada; sus sesiones abiertas se han cerrado.");
          })
        }
      />
    </Stack>
  );
}

const BACKUP_KIND: Record<string, string> = {
  diaria: "Diaria",
  manual: "Manual",
  "antes-de-migrar": "Antes de actualizar",
  "antes-de-restaurar": "Antes de restaurar",
};

function BackupsSection() {
  const queryClient = useQueryClient();
  const status = useQuery({ queryKey: ["backups"], queryFn: api.backupStatus });
  const now = useMutation({
    mutationFn: api.backupNow,
    onSuccess: (b) => {
      notifyOk(`Copia creada y verificada: ${b.name}`);
      void queryClient.invalidateQueries({ queryKey: ["backups"] });
    },
    onError: (e) => notifyError(e),
  });
  if (status.isLoading) return <Loader size="sm" />;
  if (status.error) return <Alert color="red">{status.error.message}</Alert>;
  const data = status.data!;
  const lastDaily = data.backups.find((b) => b.kind === "diaria");
  const stale = lastDaily && Date.now() - new Date(lastDaily.taken_at).getTime() > 2 * 86_400_000;
  return (
    <Stack gap="xs" mt="lg">
      <Group justify="space-between">
        <Title order={4}>Copias de seguridad</Title>
        {data.automatic && (
          <Button size="xs" variant="light" loading={now.isPending} onClick={() => now.mutate()}>
            Hacer una copia ahora
          </Button>
        )}
      </Group>
      {!data.automatic ? (
        <Alert color="orange" p="xs">
          Este servidor no hace copias automáticas (arrancado sin carpeta de copias o con
          --sin-copias).
        </Alert>
      ) : (
        <Text size="sm" c="dimmed">
          Una copia diaria en {data.directory}
          {data.mirror_dir ? `, duplicada en ${data.mirror_dir}` : " (sin copia en otra unidad)"}.
          Se guardan las 30 últimas y una por mes. Para restaurar, con el servidor parado:{" "}
          <code>rovlab restaurar FICHERO --si</code>.
        </Text>
      )}
      {stale && (
        <Alert color="red" p="xs">
          La última copia diaria tiene más de dos días: revisa el registro del servicio.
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
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {data.backups.slice(0, 15).map((b) => (
              <Table.Tr key={b.name}>
                <Table.Td>{new Date(b.taken_at).toLocaleString("es-ES")}</Table.Td>
                <Table.Td>{BACKUP_KIND[b.kind] ?? b.kind}</Table.Td>
                <Table.Td ta="right">{(b.size_bytes / 1024).toLocaleString("es-ES", { maximumFractionDigits: 0 })} KB</Table.Td>
                <Table.Td>
                  <Text size="xs" c="dimmed">
                    {b.name}
                  </Text>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
      <Text size="xs" c="dimmed">
        Esquema de la base de datos: {data.schema_revision ?? "sin versión"}
      </Text>
    </Stack>
  );
}

function NewUserModal({ opened, onClose }: { opened: boolean; onClose: () => void }) {
  const queryClient = useQueryClient();
  const form = useForm({
    initialValues: { username: "", display_name: "", password: "", role: "editor" as Role },
    validate: {
      username: (v) => (/^[\p{L}\p{N}._-]+$/u.test(v.trim()) ? null : "Letras, números, «.», «_» o «-»"),
      password: (v) => (v.length >= MIN_PASSWORD ? null : `Mínimo ${MIN_PASSWORD} caracteres`),
    },
  });
  const create = useMutation({
    mutationFn: api.createUser,
    onSuccess: (u) => {
      void queryClient.invalidateQueries({ queryKey: ["users"] });
      notifyOk(`Usuario «${u.username}» creado.`);
      form.reset();
      onClose();
    },
  });
  return (
    <Modal opened={opened} onClose={onClose} title="Nuevo usuario">
      <form onSubmit={form.onSubmit((v) => create.mutate(v))}>
        <Stack>
          <TextInput label="Usuario" data-autofocus {...form.getInputProps("username")} />
          <TextInput label="Nombre visible" {...form.getInputProps("display_name")} />
          <Select label="Rol" data={ROLE_OPTIONS} allowDeselect={false} {...form.getInputProps("role")} />
          <PasswordInput
            label="Contraseña inicial"
            description="Dísela al usuario; podrá cambiarla desde su menú."
            autoComplete="new-password"
            {...form.getInputProps("password")}
          />
          {create.error && <Alert color="red" p="xs">{create.error.message}</Alert>}
          <Button type="submit" loading={create.isPending}>
            Crear
          </Button>
        </Stack>
      </form>
    </Modal>
  );
}

/** Pide una contraseña nueva (dos veces). Para el propio usuario pide también la actual. */
export function PasswordModal(props: {
  title: string;
  opened: boolean;
  onClose: () => void;
  askCurrent?: boolean;
  onSubmit: (password: string, current: string) => Promise<unknown>;
}) {
  const form = useForm({
    initialValues: { current: "", password: "", repeat: "" },
    validate: {
      current: (v) => (props.askCurrent && !v ? "Obligatoria" : null),
      password: (v) => (v.length >= MIN_PASSWORD ? null : `Mínimo ${MIN_PASSWORD} caracteres`),
      repeat: (v, values) => (v === values.password ? null : "No coincide"),
    },
  });
  const save = useMutation({
    mutationFn: (v: typeof form.values) => props.onSubmit(v.password, v.current),
    onSuccess: () => {
      form.reset();
      props.onClose();
    },
  });
  return (
    <Modal opened={props.opened} onClose={props.onClose} title={props.title}>
      <form onSubmit={form.onSubmit((v) => save.mutate(v))}>
        <Stack>
          {props.askCurrent && (
            <PasswordInput label="Contraseña actual" autoComplete="current-password" {...form.getInputProps("current")} />
          )}
          <PasswordInput label="Contraseña nueva" autoComplete="new-password" {...form.getInputProps("password")} />
          <PasswordInput label="Repítela" autoComplete="new-password" {...form.getInputProps("repeat")} />
          {save.error && <Alert color="red" p="xs">{save.error.message}</Alert>}
          <Button type="submit" loading={save.isPending}>
            Guardar
          </Button>
        </Stack>
      </form>
    </Modal>
  );
}
