import {
  Alert,
  Anchor,
  Button,
  Card,
  Group,
  Loader,
  Modal,
  Stack,
  Table,
  Text,
  TextInput,
  Textarea,
  Title,
} from "@mantine/core";
import { useForm } from "@mantine/form";
import { useDisclosure } from "@mantine/hooks";
import { IconLayoutList, IconPlus } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router";

import { api, type RovIn } from "../api/client";
import { notifyError } from "../lib/notify";
import { useAuth } from "../lib/auth";

export function RovListPage() {
  const rovs = useQuery({ queryKey: ["rovs"], queryFn: api.rovs });
  const [opened, { open, close }] = useDisclosure(false);
  const { canEdit } = useAuth();

  return (
    <Stack maw={1100} mx="auto">
      <Group justify="space-between">
        <Title order={2}>ROV</Title>
        <Group gap="xs">
          {(rovs.data?.length ?? 0) > 1 && (
            <Button variant="default" leftSection={<IconLayoutList size={16} />} component={Link} to="/comparar-rov">
              Comparar ROV
            </Button>
          )}
          {canEdit && (
            <Button leftSection={<IconPlus size={16} />} onClick={open}>
              Nuevo ROV
            </Button>
          )}
        </Group>
      </Group>

      {rovs.isLoading && <Loader />}
      {rovs.error && <Alert color="red">{rovs.error.message}</Alert>}
      {rovs.data && rovs.data.length === 0 && (
        <Card withBorder>
          <Text>
            Todavía no hay ningún ROV. Crea uno y, dentro, una configuración; después podrás
            importar sus componentes desde Excel o CSV (o desde un STEP con <code>rovlab importar-step</code>
            ).
          </Text>
        </Card>
      )}
      {rovs.data && rovs.data.length > 0 && (
        <Card withBorder p={0}>
          <Table highlightOnHover verticalSpacing="sm">
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Código</Table.Th>
                <Table.Th>Nombre</Table.Th>
                <Table.Th>Tipo</Table.Th>
                <Table.Th>Configuraciones</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {rovs.data.map((rov) => (
                <Table.Tr key={rov.id}>
                  <Table.Td>
                    <Anchor component={Link} to={`/rovs/${rov.id}`} fw={600}>
                      {rov.code}
                    </Anchor>
                  </Table.Td>
                  <Table.Td>{rov.name}</Table.Td>
                  <Table.Td>{rov.rov_type}</Table.Td>
                  <Table.Td>
                    <Group gap="xs">
                      {(rov.configurations ?? []).map((c) => (
                        <Anchor key={c.id} component={Link} to={`/configurations/${c.id}`} size="sm">
                          {c.name}
                          {c.status === "frozen" ? " 🔒" : ""}
                        </Anchor>
                      ))}
                    </Group>
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Card>
      )}
      <NewRovModal opened={opened} onClose={close} />
    </Stack>
  );
}

function NewRovModal({ opened, onClose }: { opened: boolean; onClose: () => void }) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const form = useForm<RovIn>({
    initialValues: { code: "", name: "", rov_type: "", notes: "", frame_origin_description: "" },
    validate: {
      code: (v) => (v.trim() ? null : "Obligatorio"),
      name: (v) => (v.trim() ? null : "Obligatorio"),
    },
  });
  const create = useMutation({
    mutationFn: async (values: RovIn) => {
      const rov = await api.createRov(values);
      const config = await api.createConfiguration(rov.id, { name: "Base" });
      return { rov, config };
    },
    onSuccess: ({ config }) => {
      void queryClient.invalidateQueries({ queryKey: ["rovs"] });
      form.reset();
      onClose();
      navigate(`/configurations/${config.id}`);
    },
    onError: (e) => notifyError(e),
  });

  return (
    <Modal opened={opened} onClose={onClose} title="Nuevo ROV">
      <form onSubmit={form.onSubmit((v) => create.mutate(v))}>
        <Stack>
          <TextInput label="Código" placeholder="10inchRov" required {...form.getInputProps("code")} />
          <TextInput label="Nombre" required {...form.getInputProps("name")} />
          <TextInput label="Tipo" placeholder="Observación, trabajo…" {...form.getInputProps("rov_type")} />
          <Textarea
            label="Origen de coordenadas"
            description="Dónde está físicamente el punto (0, 0, 0) del ROV"
            autosize
            {...form.getInputProps("frame_origin_description")}
          />
          <Textarea label="Notas" autosize {...form.getInputProps("notes")} />
          <Text size="xs" c="dimmed">
            Se crea también una configuración «Base» vacía.
          </Text>
          <Group justify="flex-end">
            <Button type="submit" loading={create.isPending}>
              Crear
            </Button>
          </Group>
        </Stack>
      </form>
    </Modal>
  );
}
