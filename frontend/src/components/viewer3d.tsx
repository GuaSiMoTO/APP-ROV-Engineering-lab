// Lo que comparten la tarjeta «Vista 3D» y la vista 3D de las propuestas del solver, sin
// three.js: el visor se carga aparte (React.lazy) solo cuando se abre.
import { Alert, Group, Loader, Text } from "@mantine/core";
import { Component as ReactComponent, lazy, type ReactNode } from "react";

import type { Configuration } from "../api/client";

export const RovViewer3D = lazy(() => import("./RovViewer3D"));

export type Vec = [number, number, number];

export class ViewerBoundary extends ReactComponent<{ children: ReactNode; resetKey: string }, { error: string | null }> {
  state = { error: null as string | null };
  static getDerivedStateFromError(e: unknown) {
    return { error: e instanceof Error ? e.message : String(e) };
  }
  componentDidUpdate(prev: { resetKey: string }) {
    if (prev.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null });
  }
  render() {
    if (this.state.error) {
      return <Alert color="red">No se ha podido mostrar el modelo 3D: {this.state.error}</Alert>;
    }
    return this.props.children;
  }
}

export function ViewerLoading(props: { height: number }) {
  return (
    <Group h={props.height} justify="center">
      <Loader size="sm" />
      <Text size="sm" c="dimmed">
        Cargando el modelo…
      </Text>
    </Group>
  );
}

/** Huella corta para que el navegador pida el modelo de nuevo cuando cambia. */
function shortHash(text: string): string {
  let h = 5381;
  for (let i = 0; i < text.length; i++) h = ((h << 5) + h + text.charCodeAt(i)) | 0;
  return (h >>> 0).toString(36);
}

/** URL del .glb de la configuración, que cambia cuando cambian sus datos, formas o mallas. */
export function modelUrl(config: Configuration): string {
  const shapes = config.components.map((c) => `${c.id}:${c.shape_sha256 ?? ""}:${c.mesh_sha256 ?? ""}`).join(",");
  return `/api/v1/configurations/${config.id}/model.glb?v=${shortHash(`${config.content_hash ?? ""}|${shapes}`)}`;
}

/** Vertical del mundo en el marco del ROV para una actitud (proa arriba θ, escora a estribor φ). */
export function verticalOf(bowUpDeg: number, heelStbDeg: number): Vec {
  const t = (bowUpDeg * Math.PI) / 180;
  const f = (heelStbDeg * Math.PI) / 180;
  return [Math.sin(t), Math.cos(t) * Math.sin(f), Math.cos(t) * Math.cos(f)];
}

export const KG_PER_N = 1 / 9.80665;
