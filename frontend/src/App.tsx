import { Anchor, AppShell, Group, Text, Title } from "@mantine/core";
import { Link, Route, Routes } from "react-router";

import { ConfigurationPage } from "./pages/ConfigurationPage";
import { RovListPage } from "./pages/RovListPage";
import { RovPage } from "./pages/RovPage";

export function App() {
  return (
    <AppShell header={{ height: 52 }} padding="md">
      <AppShell.Header>
        <Group h="100%" px="md" justify="space-between">
          <Anchor component={Link} to="/" underline="never" c="inherit">
            <Group gap={8}>
              <Title order={4}>ROV Engineering Lab</Title>
              <Text size="sm" c="dimmed">
                equilibrado hidrostático
              </Text>
            </Group>
          </Anchor>
          <Text size="xs" c="dimmed">
            Ejes: X proa · Y babor · Z arriba
          </Text>
        </Group>
      </AppShell.Header>
      <AppShell.Main>
        <Routes>
          <Route path="/" element={<RovListPage />} />
          <Route path="/rovs/:rovId" element={<RovPage />} />
          <Route path="/configurations/:configId" element={<ConfigurationPage />} />
          <Route path="*" element={<Text>Página no encontrada.</Text>} />
        </Routes>
      </AppShell.Main>
    </AppShell>
  );
}
