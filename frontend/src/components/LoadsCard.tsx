import { ActionIcon, Card, Table, Text, TextInput } from "@mantine/core";
import { IconPlus, IconTrash } from "@tabler/icons-react";
import { useState } from "react";

import type { ExternalLoad, ExternalLoadIn } from "../api/client";
import { notifyError } from "../lib/notify";
import { fmt, ParseError, parseQuantity } from "../lib/units";

interface Props {
  loads: ExternalLoad[];
  editable: boolean;
  onCreate: (body: ExternalLoadIn) => void;
  onDelete: (load: ExternalLoad) => void;
}

/** Fuerzas verticales puntuales: tether, sumidero, cabo… (positivas hacia arriba). */
export function LoadsCard({ loads, editable, onCreate, onDelete }: Props) {
  const [draft, setDraft] = useState({ name: "", force: "", x: "", y: "", z: "" });

  function add() {
    try {
      const body: ExternalLoadIn = {
        name: draft.name.trim(),
        force_z_n: parseQuantity(draft.force, "force"),
        point_m: [
          parseQuantity(draft.x || "0", "length"),
          parseQuantity(draft.y || "0", "length"),
          parseQuantity(draft.z || "0", "length"),
        ],
        source: "estimated",
        notes: "",
      };
      if (!body.name) throw new ParseError("Pon un nombre a la carga");
      onCreate(body);
      setDraft({ name: "", force: "", x: "", y: "", z: "" });
    } catch (e) {
      notifyError(e instanceof Error ? e.message : e, "Carga no válida");
    }
  }

  if (!editable && loads.length === 0) return null;
  return (
    <Card withBorder p="sm">
      <Text size="xs" c="dimmed" tt="uppercase" fw={600} mb={4}>
        Cargas externas (tether, sumidero…)
      </Text>
      <Table fz="xs" verticalSpacing={2} className="num">
        <Table.Thead>
          <Table.Tr>
            <Table.Th>Nombre</Table.Th>
            <Table.Th ta="right">Fz [N] (+ arriba)</Table.Th>
            <Table.Th ta="right">x [mm]</Table.Th>
            <Table.Th ta="right">y [mm]</Table.Th>
            <Table.Th ta="right">z [mm]</Table.Th>
            <Table.Th />
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {loads.map((l) => (
            <Table.Tr key={l.id}>
              <Table.Td>{l.name}</Table.Td>
              <Table.Td ta="right">{fmt(l.force_z_n, 2, { sign: true })}</Table.Td>
              {l.point_m.map((v, i) => (
                <Table.Td key={i} ta="right">
                  {fmt(v * 1000, 0)}
                </Table.Td>
              ))}
              <Table.Td w={30}>
                {editable && (
                  <ActionIcon size="xs" variant="subtle" color="red" onClick={() => onDelete(l)}>
                    <IconTrash size={13} />
                  </ActionIcon>
                )}
              </Table.Td>
            </Table.Tr>
          ))}
          {editable && (
            <Table.Tr>
              {(["name", "force", "x", "y", "z"] as const).map((k) => (
                <Table.Td key={k}>
                  <TextInput
                    size="xs"
                    placeholder={k === "name" ? "Nueva carga" : k === "force" ? "-5" : "0"}
                    value={draft[k]}
                    onChange={(e) => setDraft({ ...draft, [k]: e.currentTarget.value })}
                    onKeyDown={(e) => e.key === "Enter" && add()}
                  />
                </Table.Td>
              ))}
              <Table.Td>
                <ActionIcon size="sm" variant="light" onClick={add} aria-label="Añadir carga">
                  <IconPlus size={14} />
                </ActionIcon>
              </Table.Td>
            </Table.Tr>
          )}
        </Table.Tbody>
      </Table>
      {editable && loads.length === 0 && (
        <Text size="xs" c="dimmed" mt={4}>
          Opcional. Una carga negativa tira hacia abajo (p. ej. un tether que cuelga). Las
          fuerzas admiten unidad: «-5 N», «-0,5 kgf».
        </Text>
      )}
    </Card>
  );
}
