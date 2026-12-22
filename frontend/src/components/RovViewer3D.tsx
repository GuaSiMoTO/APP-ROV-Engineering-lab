// Visor 3D (incrementos 7 y 9). Se carga aparte (React.lazy): three.js no entra en la
// página principal. El modelo viene del servidor en glTF (un nodo por componente, con su id):
// con la malla del CAD si se importó con las formas, si no con sus celdas o como un cubo.
import { Html, Line, OrbitControls, useGLTF } from "@react-three/drei";
import { Canvas, useThree, type ThreeEvent } from "@react-three/fiber";
import { useEffect, useMemo } from "react";
import * as THREE from "three";

import type { DisplacementType } from "../api/client";
import { fmt } from "../lib/units";

export type Posture = "level" | "rest" | "floating";
export type ColorMode = "type" | "effect";

export interface ViewerProps {
  url: string;
  posture: Posture;
  colorMode: ColorMode;
  /** Vertical en el marco del ROV (sumergido en reposo o flotando) y, flotando, la altura
   * del agua en ese marco (la superficie es n·x = offset). */
  vertical: [number, number, number] | null;
  waterOffset: number | null;
  cg: [number, number, number] | null;
  cb: [number, number, number] | null;
  /** Flotabilidad neta de cada componente (kg), para colorear por efecto. */
  effect: Map<number, number>;
  /** Empuje y peso (N) para las flechas; null para no dibujarlas. Flotando, el empuje es el
   * de la parte sumergida (igual al peso) y actúa en `floatingCb`. */
  forces: { buoyancyN: number; weightN: number; floatingCb: Vec | null } | null;
  selectedId: number | null;
  hoveredId: number | null;
  onSelect: (id: number | null) => void;
  onHover: (id: number | null, name: string | null) => void;
}

const TYPE_COLOR: Record<DisplacementType, string> = {
  solid: "#9ea3ab",
  watertight: "#5b8cc7",
  flooded: "#c3c8cf",
  foam: "#f5c842",
  ballast: "#4d4d55",
  cable: "#262626",
  trapped_air: "#8cd9f2",
};

type Vec = [number, number, number];

type Part = {
  id: number;
  name: string;
  type: DisplacementType;
  hasShape: boolean;
  /** Malla del CAD (con normales): se dibuja lisa; las de celdas, con caras planas. */
  hasMesh: boolean;
  geometry: THREE.BufferGeometry;
};

const UP = new THREE.Vector3(0, 0, 1);
const Y_AXIS = new THREE.Vector3(0, 1, 0);
const BUOYANCY_COLOR = "#1c7ed6";
const WEIGHT_COLOR = "#e03131";
const KG_PER_N = 1 / 9.80665;

/** Flecha de una fuerza: nace en `origin` y apunta en `dir` (marco del ROV), siempre visible
 * a través de las piezas. */
function Arrow(props: { origin: Vec; dir: THREE.Vector3; length: number; color: string; label: string }) {
  const head = props.length * 0.28;
  const shaft = props.length - head;
  const radius = props.length * 0.03;
  const q = useMemo(() => new THREE.Quaternion().setFromUnitVectors(Y_AXIS, props.dir.clone().normalize()), [props.dir]);
  return (
    <group position={props.origin} quaternion={q}>
      <mesh position={[0, shaft / 2, 0]} renderOrder={20}>
        <cylinderGeometry args={[radius, radius, shaft, 16]} />
        <meshBasicMaterial color={props.color} depthTest={false} transparent opacity={0.9} />
      </mesh>
      <mesh position={[0, shaft + head / 2, 0]} renderOrder={20}>
        <coneGeometry args={[radius * 2.6, head, 20]} />
        <meshBasicMaterial color={props.color} depthTest={false} transparent opacity={0.9} />
      </mesh>
      <Label position={[0, props.length, 0]} text={props.label} color={props.color} beside />
    </group>
  );
}


function effectColor(value: number | undefined, max: number): string {
  if (value === undefined) return "#bbbbbb";
  const t = Math.min(1, Math.abs(value) / (max || 1));
  const c = new THREE.Color(value >= 0 ? "#1c7ed6" : "#e03131");
  return `#${new THREE.Color("#e9ecef").lerp(c, 0.35 + 0.65 * t).getHexString()}`;
}

/** Encuadra la cámara la primera vez y cada vez que cambia el modelo. */
function Frame(props: { center: THREE.Vector3; size: number }) {
  const { camera, controls } = useThree();
  useEffect(() => {
    const { center, size } = props;
    // Marco del ROV girado a Y arriba: X proa, Y arriba, Z estribor. Vista de tres cuartos
    // desde la amura de estribor, algo por encima.
    const target = new THREE.Vector3(center.x, center.z, -center.y);
    camera.position.set(target.x + size * 0.5, target.y + size * 0.38, target.z + size * 0.72);
    camera.near = size / 100;
    camera.far = size * 100;
    camera.updateProjectionMatrix();
    const orbit = controls as unknown as { target: THREE.Vector3; update: () => void } | null;
    if (orbit) {
      orbit.target.copy(target);
      orbit.update();
    }
  }, [props.center.x, props.center.y, props.center.z, props.size, camera, controls]);
  return null;
}

function Label(props: { position: [number, number, number]; text: string; color: string; beside?: boolean }) {
  return (
    <Html position={props.position} center={!props.beside} style={{ pointerEvents: "none" }}>
      <span
        style={{
          display: "inline-block",
          transform: props.beside ? "translate(10px, -50%)" : undefined,
          font: "600 11px system-ui, sans-serif",
          color: props.color,
          background: "rgba(255,255,255,0.8)",
          padding: "0 3px",
          borderRadius: 3,
          whiteSpace: "nowrap",
        }}
      >
        {props.text}
      </span>
    </Html>
  );
}

function Scene(props: ViewerProps) {
  const gltf = useGLTF(props.url, false, false);
  const parts = useMemo(() => {
    const out: Part[] = [];
    gltf.scene.traverse((o) => {
      const mesh = o as THREE.Mesh;
      const data = o.userData as {
        component_id?: number;
        name?: string;
        displacement_type?: DisplacementType;
        has_shape?: boolean;
        has_mesh?: boolean;
      };
      if (mesh.isMesh && data.component_id !== undefined) {
        out.push({
          id: data.component_id,
          name: data.name ?? o.name,
          type: data.displacement_type ?? "solid",
          hasShape: data.has_shape ?? false,
          hasMesh: data.has_mesh ?? false,
          geometry: mesh.geometry,
        });
      }
    });
    return out;
  }, [gltf]);

  const bounds = useMemo(() => {
    const box = new THREE.Box3();
    for (const p of parts) {
      p.geometry.computeBoundingBox();
      if (p.geometry.boundingBox) box.union(p.geometry.boundingBox);
    }
    if (box.isEmpty()) box.set(new THREE.Vector3(-0.2, -0.2, -0.2), new THREE.Vector3(0.2, 0.2, 0.2));
    const size = box.getSize(new THREE.Vector3()).length();
    return { box, center: box.getCenter(new THREE.Vector3()), size };
  }, [parts]);

  const maxEffect = useMemo(
    () => Math.max(0, ...[...props.effect.values()].map((v) => Math.abs(v))),
    [props.effect],
  );

  // Postura: giro que lleva la vertical del ROV a Z del mundo, alrededor del CG (en reposo)
  // o del origen con la superficie a z = 0 (flotando).
  const posture = useMemo(() => {
    const q = new THREE.Quaternion();
    const pivot = new THREE.Vector3();
    let lift = 0;
    if (props.posture !== "level" && props.vertical) {
      q.setFromUnitVectors(new THREE.Vector3(...props.vertical).normalize(), UP);
      if (props.posture === "floating") lift = -(props.waterOffset ?? 0);
      else if (props.cg) pivot.set(...props.cg);
    }
    return { q, pivot, lift };
  }, [props.posture, props.vertical, props.waterOffset, props.cg]);

  const marker = bounds.size * 0.012;
  const axis = bounds.size * 0.18;
  const floating = props.posture === "floating";

  // Flechas: la vertical del mundo expresada en el marco del ROV (nivelado, el eje Z).
  const arrows = useMemo(() => {
    const f = props.forces;
    if (!f || !props.cg) return null;
    const up =
      props.posture !== "level" && props.vertical
        ? new THREE.Vector3(...props.vertical).normalize()
        : new THREE.Vector3(0, 0, 1);
    const buoyancy = floating ? f.weightN : f.buoyancyN;
    const at = floating ? f.floatingCb : props.cb;
    if (!at) return null;
    const longest = bounds.size * 0.17;
    const scale = longest / Math.max(buoyancy, f.weightN, 1e-9);
    return {
      up,
      down: up.clone().negate(),
      at,
      buoyancyLength: buoyancy * scale,
      weightLength: f.weightN * scale,
      buoyancyLabel: `${floating ? "Empuje (sumergido)" : "Empuje"} ${fmt(buoyancy, 1)} N · ${fmt(buoyancy * KG_PER_N, 2)} kg`,
      weightLabel: `Peso ${fmt(f.weightN, 1)} N · ${fmt(f.weightN * KG_PER_N, 2)} kg`,
    };
  }, [props.forces, props.cg, props.cb, props.vertical, props.posture, floating, bounds.size]);

  return (
    <>
      <Frame center={bounds.center} size={bounds.size} />
      {/* Marco del ROV (Z arriba) → three.js (Y arriba). */}
      <group rotation={[-Math.PI / 2, 0, 0]}>
        <group position={[posture.pivot.x, posture.pivot.y, posture.pivot.z + posture.lift]}>
          <group quaternion={posture.q}>
            <group position={[-posture.pivot.x, -posture.pivot.y, -posture.pivot.z]}>
              {parts.map((p) => {
                const selected = p.id === props.selectedId;
                const hovered = p.id === props.hoveredId;
                const color =
                  props.colorMode === "type" ? TYPE_COLOR[p.type] : effectColor(props.effect.get(p.id), maxEffect);
                return (
                  <mesh
                    key={p.id}
                    geometry={p.geometry}
                    onClick={(e: ThreeEvent<MouseEvent>) => {
                      e.stopPropagation();
                      props.onSelect(p.id);
                    }}
                    onPointerOver={(e: ThreeEvent<PointerEvent>) => {
                      e.stopPropagation();
                      props.onHover(p.id, p.name);
                    }}
                    onPointerOut={() => props.onHover(null, null)}
                  >
                    <meshStandardMaterial
                      color={color}
                      flatShading={!p.hasMesh}
                      transparent={!p.hasShape || (props.selectedId !== null && !selected)}
                      opacity={!p.hasShape ? 0.45 : props.selectedId !== null && !selected ? 0.55 : 1}
                      depthWrite={p.hasShape && (props.selectedId === null || selected)}
                      emissive={selected ? "#ff8a00" : hovered ? "#555555" : "#000000"}
                      emissiveIntensity={selected ? 0.55 : hovered ? 0.35 : 0}
                      roughness={p.hasMesh ? 0.55 : 0.85}
                      metalness={p.hasMesh ? 0.05 : 0}
                      side={p.hasMesh ? THREE.DoubleSide : THREE.FrontSide}
                    />
                  </mesh>
                );
              })}
              {props.cg && props.cb && (
                <Line points={[props.cg, props.cb]} color="#1c7ed6" lineWidth={2} depthTest={false} />
              )}
              {props.cg && (
                <mesh position={props.cg} renderOrder={10}>
                  <sphereGeometry args={[marker, 20, 14]} />
                  <meshBasicMaterial color="#111111" depthTest={false} />
                  <Label position={[0, 0, -marker * 2.6]} text="CG" color="#111" />
                </mesh>
              )}
              {props.cb && (
                <mesh position={props.cb} renderOrder={10}>
                  <sphereGeometry args={[marker, 20, 14]} />
                  <meshBasicMaterial color="#1c7ed6" depthTest={false} />
                  <Label position={[0, 0, marker * 2.6]} text="CB" color="#1c7ed6" />
                </mesh>
              )}
              {arrows && (
                <>
                  <Arrow
                    origin={arrows.at}
                    dir={arrows.up}
                    length={arrows.buoyancyLength}
                    color={BUOYANCY_COLOR}
                    label={arrows.buoyancyLabel}
                  />
                  <Arrow
                    origin={props.cg!}
                    dir={arrows.down}
                    length={arrows.weightLength}
                    color={WEIGHT_COLOR}
                    label={arrows.weightLabel}
                  />
                </>
              )}
              {/* Ejes del ROV en su origen */}
              <Line points={[[0, 0, 0], [axis, 0, 0]]} color="#e03131" lineWidth={2} />
              <Line points={[[0, 0, 0], [0, axis, 0]]} color="#2f9e44" lineWidth={2} />
              <Line points={[[0, 0, 0], [0, 0, axis]]} color="#1971c2" lineWidth={2} />
              <Label position={[axis * 1.15, 0, 0]} text="X proa" color="#e03131" />
              <Label position={[0, axis * 1.15, 0]} text="Y babor" color="#2f9e44" />
              <Label position={[0, 0, axis * 1.15]} text="Z arriba" color="#1971c2" />
            </group>
          </group>
        </group>
        {floating ? (
          <mesh position={[bounds.center.x, bounds.center.y, 0]} renderOrder={5}>
            <planeGeometry args={[bounds.size * 3, bounds.size * 3]} />
            <meshStandardMaterial
              color="#4dabf7"
              transparent
              opacity={0.28}
              side={THREE.DoubleSide}
              depthWrite={false}
            />
          </mesh>
        ) : (
          <gridHelper
            args={[bounds.size * 2, 20, "#adb5bd", "#dee2e6"]}
            rotation={[Math.PI / 2, 0, 0]}
            position={[bounds.center.x, bounds.center.y, bounds.box.min.z - bounds.size * 0.05]}
          />
        )}
      </group>
    </>
  );
}

export default function RovViewer3D(props: ViewerProps & { height: number }) {
  return (
    <Canvas
      style={{ height: props.height, background: "linear-gradient(#f8f9fa, #e9ecef)" }}
      camera={{ fov: 40, position: [1, 0.7, 1.3] }}
      onPointerMissed={() => props.onSelect(null)}
      dpr={[1, 2]}
    >
      <ambientLight intensity={0.55} />
      <hemisphereLight args={["#ffffff", "#b0b8c4", 0.6]} />
      <directionalLight position={[3, 5, 2]} intensity={1.1} />
      <directionalLight position={[-3, 2, -2]} intensity={0.35} />
      <Scene {...props} />
      <OrbitControls makeDefault enableDamping dampingFactor={0.15} />
    </Canvas>
  );
}
