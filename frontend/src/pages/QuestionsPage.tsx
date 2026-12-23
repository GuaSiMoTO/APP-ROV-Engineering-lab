// Preguntas para el técnico (incremento 12): las dudas abiertas de la especificación y las que
// se vayan añadiendo, para que el técnico las conteste cuando pueda, sin tener que coincidir.
// Cualquiera con sesión puede responder; crear, cambiar o borrar preguntas exige rol editor.
import {
  ActionIcon,
  Alert,
  Anchor,
  Badge,
  Button,
  Card,
  Group,
  Loader,
  Menu,
  Modal,
  SegmentedControl,
  Select,
  Stack,
  Text,
  Textarea,
  Title,
} from "@mantine/core";
import { IconDots, IconDownload, IconPlus } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { api, type Question, type QuestionStatus } from "../api/client";
import { useAuth } from "../lib/auth";
import { notifyError, notifyOk } from "../lib/notify";

export const QUESTION_STATUS: Record<QuestionStatus, { label: string; color: string }> = {
  open: { label: "Abierta", color: "orange" },
  answered: { label: "Respondida", color: "blue" },
  resolved: { label: "Resuelta", color: "teal" },
};

type Filter = QuestionStatus | "all";

export function QuestionsPage() {
  const { canEdit } = useAuth();
  const [filter, setFilter] = useState<Filter>("open");
  const [editing, setEditing] = useState<Question | "new" | null>(null);
  const questions = useQuery({ queryKey: ["questions"], queryFn: api.questions });

  const all = questions.data ?? [];
  const count = (s: QuestionStatus) => all.filter((q) => q.status === s).length;
  const shown = filter === "all" ? all : all.filter((q) => q.status === filter);

  return (
    <Stack gap="sm" maw={1000} mx="auto">
      <Group justify="space-between" align="flex-end">
        <div>
          <Title order={3}>Preguntas para el técnico</Title>
          <Text size="sm" c="dimmed" maw={700}>
            Lo que falta saber para cerrar los cálculos con datos reales. Contesta lo que sepas, aunque sea en parte:
            cada respuesta queda con su autor y su fecha, y se puede completar después.
          </Text>
        </div>
        <Group gap="xs">
          <Button
            size="xs"
            variant="default"
            leftSection={<IconDownload size={14} />}
            component="a"
            href={api.questionsMarkdownUrl}
            download
          >
            Descargar (Markdown)
          </Button>
          {canEdit && (
            <Button size="xs" leftSection={<IconPlus size={14} />} onClick={() => setEditing("new")}>
              Nueva pregunta
            </Button>
          )}
        </Group>
      </Group>
      <SegmentedControl
        value={filter}
        onChange={(v) => setFilter(v as Filter)}
        data={[
          { value: "open", label: `Abiertas (${count("open")})` },
          { value: "answered", label: `Respondidas (${count("answered")})` },
          { value: "resolved", label: `Resueltas (${count("resolved")})` },
          { value: "all", label: `Todas (${all.length})` },
        ]}
        style={{ alignSelf: "flex-start" }}
      />
      {questions.isLoading && <Loader />}
      {questions.error && <Alert color="red">{questions.error.message}</Alert>}
      {questions.data && shown.length === 0 && (
        <Text size="sm" c="dimmed">
          No hay preguntas {filter === "open" ? "abiertas" : "aquí"}.
        </Text>
      )}
      {shown.map((q) => (
        <QuestionCard key={q.id} question={q} canEdit={canEdit} onEdit={() => setEditing(q)} />
      ))}
      <QuestionModal editing={editing} onClose={() => setEditing(null)} />
    </Stack>
  );
}

function QuestionCard({ question: q, canEdit, onEdit }: { question: Question; canEdit: boolean; onEdit: () => void }) {
  const queryClient = useQueryClient();
  const [answer, setAnswer] = useState("");
  const done = (message?: string) => {
    void queryClient.invalidateQueries({ queryKey: ["questions"] });
    if (message) notifyOk(message);
  };
  const reply = useMutation({
    mutationFn: () => api.answerQuestion(q.id, answer),
    onSuccess: () => {
      setAnswer("");
      done(`Respuesta a ${q.code} guardada.`);
    },
    onError: (e) => notifyError(e),
  });
  const status = useMutation({
    mutationFn: (s: QuestionStatus) => api.updateQuestion(q.id, { status: s }),
    onSuccess: () => done(),
    onError: (e) => notifyError(e),
  });
  const remove = useMutation({
    mutationFn: () => api.deleteQuestion(q.id),
    onSuccess: () => done(`Pregunta ${q.code} borrada.`),
    onError: (e) => notifyError(e),
  });
  const st = QUESTION_STATUS[q.status];

  return (
    <Card withBorder p="sm">
      <Group justify="space-between" align="flex-start" wrap="nowrap">
        <Group gap={6}>
          <Badge variant="filled" color="dark">
            {q.code}
          </Badge>
          <Badge variant="light" color={st.color}>
            {st.label}
          </Badge>
          {q.rov_code && (
            <Badge variant="outline" color="gray">
              {q.rov_code}
            </Badge>
          )}
        </Group>
        {canEdit && (
          <Menu position="bottom-end">
            <Menu.Target>
              <ActionIcon variant="subtle" color="gray" aria-label={`Acciones de ${q.code}`}>
                <IconDots size={16} />
              </ActionIcon>
            </Menu.Target>
            <Menu.Dropdown>
              {q.status !== "resolved" ? (
                <Menu.Item onClick={() => status.mutate("resolved")}>Marcar como resuelta</Menu.Item>
              ) : (
                <Menu.Item onClick={() => status.mutate(q.answers.length ? "answered" : "open")}>Reabrir</Menu.Item>
              )}
              <Menu.Item onClick={onEdit}>Editar</Menu.Item>
              <Menu.Item color="red" disabled={q.answers.length > 0} onClick={() => remove.mutate()}>
                Borrar{q.answers.length > 0 ? " (tiene respuestas)" : ""}
              </Menu.Item>
            </Menu.Dropdown>
          </Menu>
        )}
      </Group>
      <Text mt={6} style={{ whiteSpace: "pre-wrap" }}>
        {q.text}
      </Text>
      {q.why && (
        <Text size="sm" c="dimmed" mt={4}>
          <b>Por qué importa:</b> {q.why}
        </Text>
      )}
      {q.hint && (
        <Text size="sm" c="dimmed">
          <b>Dónde se aplica:</b> {q.hint}
        </Text>
      )}
      {q.answers.length > 0 && (
        <Stack gap={6} mt="sm">
          {q.answers.map((a) => (
            <Card key={a.id} p="xs" bg="gray.0" radius="sm">
              <Text size="xs" c="dimmed">
                {a.answered_by}, {new Date(a.answered_at).toLocaleString("es-ES", { dateStyle: "short", timeStyle: "short" })}
              </Text>
              <Text size="sm" style={{ whiteSpace: "pre-wrap" }}>
                {a.text}
              </Text>
            </Card>
          ))}
        </Stack>
      )}
      {q.status !== "resolved" && (
        <Stack gap={6} mt="sm">
          <Textarea
            placeholder={q.answers.length ? "Completar la respuesta…" : "Tu respuesta…"}
            aria-label={`Respuesta a ${q.code}`}
            autosize
            minRows={2}
            value={answer}
            onChange={(e) => setAnswer(e.currentTarget.value)}
          />
          <Group justify="flex-end">
            <Button size="xs" disabled={!answer.trim()} loading={reply.isPending} onClick={() => reply.mutate()}>
              Responder
            </Button>
          </Group>
        </Stack>
      )}
    </Card>
  );
}

function QuestionModal({ editing, onClose }: { editing: Question | "new" | null; onClose: () => void }) {
  const queryClient = useQueryClient();
  const rovs = useQuery({ queryKey: ["rovs"], queryFn: api.rovs, enabled: editing !== null });
  const current = editing === "new" ? null : editing;
  const [text, setText] = useState("");
  const [why, setWhy] = useState("");
  const [hint, setHint] = useState("");
  const [rovId, setRovId] = useState<string | null>(null);
  const [loadedFor, setLoadedFor] = useState<Question | "new" | null>(null);
  if (editing !== loadedFor) {
    setLoadedFor(editing);
    setText(current?.text ?? "");
    setWhy(current?.why ?? "");
    setHint(current?.hint ?? "");
    setRovId(current?.rov_id ? String(current.rov_id) : null);
  }
  const save = useMutation({
    mutationFn: () =>
      current
        ? api.updateQuestion(current.id, { text, why, hint })
        : api.createQuestion({ text, why, hint, rov_id: rovId ? Number(rovId) : null }),
    onSuccess: (q) => {
      void queryClient.invalidateQueries({ queryKey: ["questions"] });
      notifyOk(current ? `Pregunta ${q.code} cambiada.` : `Pregunta ${q.code} añadida.`);
      onClose();
    },
    onError: (e) => notifyError(e),
  });
  return (
    <Modal opened={editing !== null} onClose={onClose} title={current ? `Editar ${current.code}` : "Nueva pregunta"} size="lg">
      <Stack gap="sm">
        <Textarea label="Pregunta" autosize minRows={2} value={text} onChange={(e) => setText(e.currentTarget.value)} />
        <Textarea
          label="Por qué importa"
          description="Qué cálculo depende de la respuesta"
          autosize
          value={why}
          onChange={(e) => setWhy(e.currentTarget.value)}
        />
        <Textarea
          label="Dónde se aplica"
          description="Dónde se mete la respuesta en la aplicación"
          autosize
          value={hint}
          onChange={(e) => setHint(e.currentTarget.value)}
        />
        {!current && (
          <Select
            label="ROV"
            placeholder="General (todos los ROV)"
            clearable
            data={(rovs.data ?? []).map((r) => ({ value: String(r.id), label: `${r.code} · ${r.name}` }))}
            value={rovId}
            onChange={setRovId}
          />
        )}
        <Group justify="space-between">
          <Text size="xs" c="dimmed">
            {current ? "" : "El código (Q10, Q11…) se asigna solo."}
          </Text>
          <Group gap="xs">
            <Button variant="default" onClick={onClose}>
              Cancelar
            </Button>
            <Button disabled={!text.trim()} loading={save.isPending} onClick={() => save.mutate()}>
              Guardar
            </Button>
          </Group>
        </Group>
      </Stack>
    </Modal>
  );
}

/** Enlace de la cabecera con el número de preguntas abiertas. */
export function QuestionsLink() {
  const questions = useQuery({ queryKey: ["questions"], queryFn: api.questions, staleTime: 60_000 });
  const open = (questions.data ?? []).filter((q) => q.status === "open").length;
  return (
    <Anchor component={Link} to="/preguntas" size="sm">
      <Group gap={4} wrap="nowrap">
        Preguntas
        {open > 0 && (
          <Badge size="xs" color="orange" circle={open < 10}>
            {open}
          </Badge>
        )}
      </Group>
    </Anchor>
  );
}
