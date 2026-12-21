import { notifications } from "@mantine/notifications";

export function notifyError(error: unknown, title = "No se ha podido completar") {
  const message = error instanceof Error ? error.message : String(error);
  notifications.show({ color: "red", title, message, autoClose: 8000 });
}

export function notifyOk(message: string) {
  notifications.show({ color: "green", message, autoClose: 3000 });
}
