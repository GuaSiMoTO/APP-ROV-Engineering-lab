// Sesión del usuario: la puerta de entrada (alta del primer admin o login) y el contexto
// con el usuario y sus permisos para el resto de la aplicación.
import { Alert, Button, Center, Loader, Paper, PasswordInput, Stack, Text, TextInput, Title } from "@mantine/core";
import { useForm } from "@mantine/form";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useEffect, type ReactNode } from "react";

import { api, UNAUTHORIZED_EVENT, type User } from "../api/client";

export const MIN_PASSWORD = 8;

interface AuthValue {
  user: User;
  /** Puede crear y modificar datos (editor o admin). */
  canEdit: boolean;
  isAdmin: boolean;
  logout: () => void;
}

const AuthContext = createContext<AuthValue | null>(null);

export function useAuth(): AuthValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth fuera de AuthGate");
  return value;
}

export function AuthGate({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const status = useQuery({ queryKey: ["auth"], queryFn: api.authStatus, staleTime: Infinity });

  useEffect(() => {
    // Una respuesta 401 en cualquier consulta: la sesión ha caducado o se ha cerrado
    const onUnauthorized = () => void queryClient.invalidateQueries({ queryKey: ["auth"] });
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
  }, [queryClient]);

  const afterAuth = (user: User | null) => {
    // Lo cacheado pertenece a la sesión anterior: se descarta todo
    queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== "auth" });
    queryClient.setQueryData(["auth"], { setup_required: false, user });
  };
  const logout = useMutation({ mutationFn: api.logout, onSettled: () => afterAuth(null) });

  if (status.isLoading) {
    return (
      <Center h="100vh">
        <Loader />
      </Center>
    );
  }
  if (status.error || !status.data) {
    return (
      <Center h="100vh">
        <Alert color="red" title="No se puede conectar con el servidor">
          {status.error?.message}
        </Alert>
      </Center>
    );
  }
  const { user, setup_required } = status.data;
  if (!user) {
    return <LoginScreen setup={setup_required} onDone={afterAuth} />;
  }
  const value: AuthValue = {
    user,
    canEdit: user.role !== "viewer",
    isAdmin: user.role === "admin",
    logout: () => logout.mutate(),
  };
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

function LoginScreen({ setup, onDone }: { setup: boolean; onDone: (u: User) => void }) {
  const form = useForm({
    initialValues: { username: "", display_name: "", password: "", repeat: "" },
    validate: {
      username: (v) => (v.trim() ? null : "Obligatorio"),
      password: (v) =>
        !v ? "Obligatoria" : setup && v.length < MIN_PASSWORD ? `Mínimo ${MIN_PASSWORD} caracteres` : null,
      repeat: (v, values) => (setup && v !== values.password ? "No coincide" : null),
    },
  });
  const submit = useMutation({
    mutationFn: (v: typeof form.values) =>
      setup
        ? api.setup({ username: v.username, password: v.password, display_name: v.display_name })
        : api.login({ username: v.username, password: v.password }),
    onSuccess: onDone,
  });

  return (
    <Center h="100vh" bg="gray.0">
      <Paper withBorder shadow="sm" p="xl" w={380}>
        <form onSubmit={form.onSubmit((v) => submit.mutate(v))}>
          <Stack>
            <div>
              <Title order={3}>ROV Engineering Lab</Title>
              <Text size="sm" c="dimmed">
                {setup ? "Primer arranque: crea la cuenta de administrador" : "Inicia sesión"}
              </Text>
            </div>
            <TextInput label="Usuario" autoComplete="username" autoFocus {...form.getInputProps("username")} />
            {setup && (
              <TextInput label="Nombre visible" placeholder="opcional" {...form.getInputProps("display_name")} />
            )}
            <PasswordInput
              label="Contraseña"
              autoComplete={setup ? "new-password" : "current-password"}
              {...form.getInputProps("password")}
            />
            {setup && (
              <PasswordInput label="Repite la contraseña" autoComplete="new-password" {...form.getInputProps("repeat")} />
            )}
            {submit.error && (
              <Alert color="red" p="xs">
                {submit.error.message}
              </Alert>
            )}
            <Button type="submit" loading={submit.isPending}>
              {setup ? "Crear administrador y entrar" : "Entrar"}
            </Button>
            {!setup && (
              <Text size="xs" c="dimmed">
                ¿Sin cuenta o sin contraseña? Pídesela a un administrador.
              </Text>
            )}
          </Stack>
        </form>
      </Paper>
    </Center>
  );
}
