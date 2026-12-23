import { Anchor, AppShell, Button, Group, Menu, Text, Title } from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { IconChevronDown, IconKey, IconLogout, IconUsers } from "@tabler/icons-react";
import { Link, Route, Routes, useNavigate } from "react-router";

import { api } from "./api/client";
import { useAuth } from "./lib/auth";
import { notifyOk } from "./lib/notify";
import { ComparePage } from "./pages/ComparePage";
import { FleetPage } from "./pages/FleetPage";
import { LibraryPage } from "./pages/LibraryPage";
import { MeasurePage } from "./pages/MeasurePage";
import { MeasureSheetPage } from "./pages/MeasureSheetPage";
import { QuestionsLink, QuestionsPage } from "./pages/QuestionsPage";
import { StepPage } from "./pages/StepPage";
import { ConfigurationPage } from "./pages/ConfigurationPage";
import { RovListPage } from "./pages/RovListPage";
import { RovPage } from "./pages/RovPage";
import { SolverPage } from "./pages/SolverPage";
import { ReportPage } from "./pages/ReportPage";
import { TestSessionPage } from "./pages/TestSessionPage";
import { PasswordModal, ROLE_LABEL, UsersPage } from "./pages/UsersPage";

export function App() {
  return (
    <AppShell header={{ height: 52 }} padding="md">
      <AppShell.Header>
        <Group h="100%" px="md" justify="space-between" wrap="nowrap">
          <Anchor component={Link} to="/" underline="never" c="inherit">
            <Group gap={8}>
              <Title order={4} style={{ whiteSpace: "nowrap" }} visibleFrom="xs">
                ROV Engineering Lab
              </Title>
              <Title order={4} style={{ whiteSpace: "nowrap" }} hiddenFrom="xs">
                ROV Lab
              </Title>
              <Text size="sm" c="dimmed" visibleFrom="sm">
                equilibrado hidrostático
              </Text>
            </Group>
          </Anchor>
          <Group gap="md" wrap="nowrap">
            <QuestionsLink />
            <Anchor component={Link} to="/biblioteca" size="sm">
              Biblioteca
            </Anchor>
            <Text size="xs" c="dimmed" visibleFrom="md">
              Ejes: X proa · Y babor · Z arriba
            </Text>
            <UserMenu />
          </Group>
        </Group>
      </AppShell.Header>
      <AppShell.Main>
        <Routes>
          <Route path="/" element={<RovListPage />} />
          <Route path="/rovs/:rovId" element={<RovPage />} />
          <Route path="/configurations/:configId" element={<ConfigurationPage />} />
          <Route path="/configurations/:configId/solver" element={<SolverPage />} />
          <Route path="/configurations/:configId/medir" element={<MeasurePage />} />
          <Route path="/configurations/:configId/hoja" element={<MeasureSheetPage />} />
          <Route path="/preguntas" element={<QuestionsPage />} />
          <Route path="/comparar" element={<ComparePage />} />
          <Route path="/comparar-rov" element={<FleetPage />} />
          <Route path="/ensayos/:sessionId" element={<TestSessionPage />} />
          <Route path="/informes/:reportId" element={<ReportPage />} />
          <Route path="/usuarios" element={<UsersPage />} />
          <Route path="/biblioteca" element={<LibraryPage />} />
          <Route path="/step/:stepId" element={<StepPage />} />
          <Route path="*" element={<Text>Página no encontrada.</Text>} />
        </Routes>
      </AppShell.Main>
    </AppShell>
  );
}

function UserMenu() {
  const { user, isAdmin, logout } = useAuth();
  const navigate = useNavigate();
  const [passwordOpen, passwordHandlers] = useDisclosure(false);
  return (
    <>
      <Menu position="bottom-end">
        <Menu.Target>
          <Button variant="subtle" size="compact-sm" rightSection={<IconChevronDown size={14} />}>
            {user.display_name || user.username}
            {user.role === "viewer" && (
              <Text span size="xs" c="dimmed" ml={6}>
                (solo consulta)
              </Text>
            )}
          </Button>
        </Menu.Target>
        <Menu.Dropdown>
          <Menu.Label>
            {user.username} · {ROLE_LABEL[user.role]}
          </Menu.Label>
          <Menu.Item leftSection={<IconKey size={14} />} onClick={passwordHandlers.open}>
            Cambiar contraseña
          </Menu.Item>
          {isAdmin && (
            <Menu.Item leftSection={<IconUsers size={14} />} onClick={() => navigate("/usuarios")}>
              Usuarios y copias
            </Menu.Item>
          )}
          <Menu.Divider />
          <Menu.Item leftSection={<IconLogout size={14} />} onClick={logout}>
            Cerrar sesión
          </Menu.Item>
        </Menu.Dropdown>
      </Menu>
      <PasswordModal
        title="Cambiar mi contraseña"
        askCurrent
        opened={passwordOpen}
        onClose={passwordHandlers.close}
        onSubmit={(password, current) =>
          api.changePassword({ current_password: current, new_password: password }).then(() => {
            notifyOk("Contraseña cambiada; tus otras sesiones se han cerrado.");
          })
        }
      />
    </>
  );
}
