// Visor 3D (incrementos 7, 9 y 10). Se carga aparte (React.lazy): three.js no entra en la
// página principal. El modelo viene del servidor en glTF (un nodo por componente, con su id):
// con la malla del CAD si se importó con las formas, si no con sus celdas o como un cubo.
//
// Todo lo que cambia se anima hacia su valor nuevo (postura, CG, CB, piezas movidas y
// piezas añadidas por el solver), y las flechas de fuerza siguen siempre la vertical.
//
// Con `move` (incremento 13), la pieza seleccionada lleva unas flechas para arrastrarla en los
// ejes del ROV; cada cambio de posición se avisa con `onMove` para recalcular al momento.
import { Html, Line, OrbitControls, TransformControls, useGLTF } from "@react-three/drei";
import { Canvas, useFrame, useThree, type ThreeEvent } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import * as THREE from "three";

import type { DisplacementType } from "../api/client";
import { fmt } from "../lib/units";
import { KG_PER_N, type Vec } from "./viewer3d";

export type Posture = "level" | "rest" | "floating";
export type ColorMode = "type" | "effect" | "pitch" | "heel";

/** Pieza que no está en el modelo (lastre o espuma que propone el solver). */
export interface ExtraPiece {
  key: string;
  position: Vec;
  volumeM3: number;
  kind: "ballast" | "foam";
  label: string;
}

export interface ViewerProps {
  url: string;
  posture: Posture;
  colorMode: ColorMode;
  /** Vertical del mundo en el marco del ROV (sumergido en reposo o flotando) y, flotando, la
   * altura del agua en ese marco (la superficie es n·x = offset). */
  vertical: Vec | null;
  waterOffset: number | null;
  cg: Vec | null;
  cb: Vec | null;
  /** Flotabilidad neta de cada componente (kg), para colorear por efecto. */
  effect: Map<number, number>;
  /** Momentos de cabeceo y escora de cada componente (N·m), para el mapa de calor. */
  moments?: Map<number, { pitch: number; heel: number }>;
  /** Empuje y peso (N) para las flechas; null para no dibujarlas. Flotando, el empuje es el
   * de la parte sumergida (igual al peso) y actúa en `floatingCb`. */
  forces: { buoyancyN: number; weightN: number; floatingCb: Vec | null } | null;
  /** Piezas añadidas (aparecen creciendo) y desplazamiento de componentes (se deslizan). */
  extras?: ExtraPiece[];
  offsets?: Map<number, Vec>;
  /** Casco translúcido, para ver lo que hay dentro (el lastre, el CG y el CB). */
  ghost?: boolean;
  selectedId: number | null;
  hoveredId: number | null;
  onSelect: (id: number | null) => void;
  onHover: (id: number | null, name: string | null) => void;
  /** Mover piezas: flechas sobre la pieza seleccionada (si está en `movable`). */
  move?: MoveOptions;
}

export interface MoveOptions {
  /** Componentes que se pueden mover (los instalados), con su CG: las flechas van en el centro
   * de su pieza 3D o, si no tiene (volumen nulo, como una batería dentro de una carcasa), en su CG. */
  movable: ReadonlyMap<number, Vec>;
  /** Paso de las flechas, en m. */
  snapM: number;
  /** Desplazamiento nuevo de la pieza (m, marco del ROV) mientras se arrastra. */
  onMove: (id: number, shift: Vec) => void;
  onDragChange: (dragging: boolean) => void;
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
const EXTRA_COLOR = { ballast: "#343a40", foam: "#fab005" };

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
const ZERO: Vec = [0, 0, 0];
const BUOYANCY_COLOR = "#1c7ed6";
const WEIGHT_COLOR = "#e03131";
const UNDERWATER = new THREE.Color("#1971c2");
/** Rapidez de las animaciones (1/s): a los ~0,8 s se ha recorrido el 95 %. */
const SPEED = 3.8;

/** Fracción del camino que se recorre en `dt` segundos (amortiguación exponencial). */
function step(dt: number): number {
  return 1 - Math.exp(-SPEED * Math.min(dt, 0.1));
}

/** Grupo que se desliza hasta `position` (la primera vez se coloca directamente). Con `hold`
 * se queda donde esté: lo mueven las flechas al arrastrar. */
function DampedGroup(props: {
  position: Vec;
  children?: ReactNode;
  groupRef?: React.RefObject<THREE.Group | null>;
  hold?: boolean;
}) {
  const own = useRef<THREE.Group>(null);
  const ref = props.groupRef ?? own;
  const placed = useRef(false);
  const target = useMemo(() => new THREE.Vector3(...props.position), [props.position]);
  useFrame((_, dt) => {
    const g = ref.current;
    if (!g) return;
    if (!placed.current) {
      g.position.copy(target);
      placed.current = true;
    } else if (!props.hold && g.position.distanceToSquared(target) > 1e-12) {
      g.position.lerp(target, step(dt));
    }
  });
  return <group ref={ref}>{props.children}</group>;
}

/** Postura animada: gira alrededor de `pivot` con `q` y sube `lift` (todo amortiguado). */
function PostureGroup(props: { q: THREE.Quaternion; pivot: THREE.Vector3; lift: number; children: ReactNode }) {
  const outer = useRef<THREE.Group>(null);
  const rot = useRef<THREE.Group>(null);
  const inner = useRef<THREE.Group>(null);
  const state = useRef<{ pivot: THREE.Vector3; lift: number; q: THREE.Quaternion } | null>(null);
  useFrame((_, dt) => {
    if (!outer.current || !rot.current || !inner.current) return;
    if (!state.current) {
      state.current = { pivot: props.pivot.clone(), lift: props.lift, q: props.q.clone() };
    } else {
      const k = step(dt);
      state.current.pivot.lerp(props.pivot, k);
      state.current.lift += (props.lift - state.current.lift) * k;
      state.current.q.slerp(props.q, k);
    }
    const s = state.current;
    outer.current.position.set(s.pivot.x, s.pivot.y, s.pivot.z + s.lift);
    rot.current.quaternion.copy(s.q);
    inner.current.position.set(-s.pivot.x, -s.pivot.y, -s.pivot.z);
  });
  return (
    <group ref={outer}>
      <group ref={rot}>
        <group ref={inner}>{props.children}</group>
      </group>
    </group>
  );
}

function Label(props: { position: Vec; text: string; color: string; beside?: boolean }) {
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

/** Flecha vertical (eje Z del mundo) que sigue a un punto del ROV mientras se mueve. */
function ForceArrow(props: {
  follow: React.RefObject<THREE.Group | null>;
  world: React.RefObject<THREE.Group | null>;
  down: boolean;
  length: number;
  color: string;
  label: string;
}) {
  const ref = useRef<THREE.Group>(null);
  const tmp = useMemo(() => new THREE.Vector3(), []);
  useFrame(() => {
    if (!ref.current || !props.follow.current || !props.world.current) return;
    props.follow.current.getWorldPosition(tmp);
    props.world.current.worldToLocal(tmp);
    ref.current.position.copy(tmp);
  });
  const q = useMemo(
    () => new THREE.Quaternion().setFromUnitVectors(Y_AXIS, props.down ? UP.clone().negate() : UP),
    [props.down],
  );
  const head = props.length * 0.28;
  const shaft = props.length - head;
  const radius = props.length * 0.03;
  return (
    <group ref={ref}>
      <group quaternion={q}>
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
    </group>
  );
}

/** Pieza añadida: un cubo de su volumen (como mínimo visible) que aparece creciendo. */
function ExtraMesh(props: { piece: ExtraPiece; minSide: number }) {
  const ref = useRef<THREE.Group>(null);
  const side = Math.max(props.piece.volumeM3 ** (1 / 3), props.minSide);
  useFrame((_, dt) => {
    const g = ref.current;
    if (!g) return;
    const s = g.scale.x + (1 - g.scale.x) * step(dt);
    g.scale.setScalar(s > 0.999 ? 1 : s);
  });
  return (
    <group position={props.piece.position}>
      <group ref={ref} scale={0.001}>
        {/* Siempre visible, aunque quede dentro del casco. */}
        <mesh renderOrder={8}>
          <boxGeometry args={[side, side, side]} />
          <meshStandardMaterial
            color={EXTRA_COLOR[props.piece.kind]}
            roughness={0.4}
            metalness={0.3}
            depthTest={false}
            transparent
            opacity={0.95}
          />
        </mesh>
      </group>
      <Label position={[0, 0, side * 0.9 + props.minSide]} text={props.piece.label} color="#212529" />
    </group>
  );
}

/** Color de un valor con signo en una escala divergente (azul +, rojo −). */
function divergingColor(value: number | undefined, max: number): string {
  if (value === undefined) return "#bbbbbb";
  // Raíz: los efectos pequeños se siguen distinguiendo del gris.
  const t = Math.sqrt(Math.min(1, Math.abs(value) / (max || 1)));
  const c = new THREE.Color(value >= 0 ? "#1c7ed6" : "#e03131");
  return `#${new THREE.Color("#e9ecef").lerp(c, 0.2 + 0.8 * t).getHexString()}`;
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

function PartMesh(props: {
  part: Part;
  color: string;
  selected: boolean;
  dimmed: boolean;
  ghost?: boolean;
  hovered: boolean;
  clip: THREE.Plane[] | undefined;
  underwater?: boolean;
  onSelect: (id: number) => void;
  onHover: (id: number | null, name: string | null) => void;
}) {
  const { part } = props;
  const color = props.underwater ? `#${new THREE.Color(props.color).lerp(UNDERWATER, 0.45).getHexString()}` : props.color;
  const transparent = !part.hasShape || props.dimmed || !!props.ghost;
  return (
    <mesh
      geometry={part.geometry}
      onClick={(e: ThreeEvent<MouseEvent>) => {
        e.stopPropagation();
        props.onSelect(part.id);
      }}
      onPointerOver={(e: ThreeEvent<PointerEvent>) => {
        e.stopPropagation();
        props.onHover(part.id, part.name);
      }}
      onPointerOut={() => props.onHover(null, null)}
    >
      <meshStandardMaterial
        color={color}
        flatShading={!part.hasMesh}
        transparent={transparent}
        opacity={props.ghost ? 0.3 : !part.hasShape ? 0.45 : props.dimmed ? 0.55 : 1}
        depthWrite={!transparent}
        emissive={props.selected ? "#ff8a00" : props.hovered ? "#555555" : "#000000"}
        emissiveIntensity={props.selected ? 0.55 : props.hovered ? 0.35 : 0}
        roughness={part.hasMesh ? 0.55 : 0.85}
        metalness={part.hasMesh ? 0.05 : 0}
        side={part.hasMesh ? THREE.DoubleSide : THREE.FrontSide}
        clippingPlanes={props.clip}
      />
    </mesh>
  );
}

// Planos de corte en el marco del ROV girado a Y arriba: la superficie del agua es y = 0.
const ABOVE_WATER = [new THREE.Plane(new THREE.Vector3(0, 1, 0), 0)];
const BELOW_WATER = [new THREE.Plane(new THREE.Vector3(0, -1, 0), 0)];

function Scene(props: ViewerProps & { dragGuard: React.RefObject<boolean> }) {
  const gltf = useGLTF(props.url, false, false);
  const partRefs = useRef(new Map<number, THREE.Group>());
  const [dragging, setDragging] = useState(false);
  const moveId =
    props.move && props.selectedId !== null && props.move.movable.has(props.selectedId) ? props.selectedId : null;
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

  // Las mallas llevan coordenadas absolutas (marco del ROV) y su grupo está en el origen: las
  // flechas van en un punto de agarre en el centro de la pieza, y lo que se arrastra se
  // convierte en desplazamiento y se aplica a la pieza en el mismo fotograma.
  const handle = useRef<THREE.Group>(null);
  const [handleReady, setHandleReady] = useState(false);
  const moveCenter = useMemo(() => {
    if (moveId === null) return null;
    const part = parts.find((p) => p.id === moveId);
    if (part) {
      part.geometry.computeBoundingBox();
      const c = part.geometry.boundingBox?.getCenter(new THREE.Vector3());
      if (c) return { center: c, visible: true };
    }
    const cg = props.move?.movable.get(moveId);
    return cg ? { center: new THREE.Vector3(...cg), visible: false } : null;
  }, [moveId, parts, props.move?.movable]);
  const moveShift = moveId === null ? ZERO : (props.offsets?.get(moveId) ?? ZERO);
  useEffect(() => {
    if (!handle.current || !moveCenter || dragging) return;
    const c = moveCenter.center;
    handle.current.position.set(c.x + moveShift[0], c.y + moveShift[1], c.z + moveShift[2]);
  }, [moveCenter, moveShift, dragging, handleReady]);

  // Escala de colores: el mayor valor absoluto de lo que se colorea.
  const scaleMax = useMemo(() => {
    const values =
      props.colorMode === "effect"
        ? [...props.effect.values()]
        : props.colorMode === "type"
          ? []
          : [...(props.moments?.values() ?? [])].map((m) => (props.colorMode === "pitch" ? m.pitch : m.heel));
    return Math.max(0, ...values.map((v) => Math.abs(v)));
  }, [props.colorMode, props.effect, props.moments]);

  const colorOf = (p: Part): string => {
    if (props.colorMode === "type") return TYPE_COLOR[p.type];
    if (props.colorMode === "effect") return divergingColor(props.effect.get(p.id), scaleMax);
    const m = props.moments?.get(p.id);
    return divergingColor(m === undefined ? undefined : props.colorMode === "pitch" ? m.pitch : m.heel, scaleMax);
  };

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
  const world = useRef<THREE.Group>(null);
  const cgRef = useRef<THREE.Group>(null);
  const cbRef = useRef<THREE.Group>(null);

  const arrows = useMemo(() => {
    const f = props.forces;
    if (!f || !props.cg) return null;
    const buoyancy = floating ? f.weightN : f.buoyancyN;
    const at = floating ? f.floatingCb : props.cb;
    if (!at) return null;
    const scale = (bounds.size * 0.17) / Math.max(buoyancy, f.weightN, 1e-9);
    return {
      at,
      buoyancyLength: buoyancy * scale,
      weightLength: f.weightN * scale,
      buoyancyLabel: `${floating ? "Empuje (sumergido)" : "Empuje"} ${fmt(buoyancy, 1)} N · ${fmt(buoyancy * KG_PER_N, 2)} kg`,
      weightLabel: `Peso ${fmt(f.weightN, 1)} N · ${fmt(f.weightN * KG_PER_N, 2)} kg`,
    };
  }, [props.forces, props.cg, props.cb, floating, bounds.size]);
  const buoyancyAnchor = useRef<THREE.Group>(null);

  return (
    <>
      <Frame center={bounds.center} size={bounds.size} />
      {/* Marco del ROV (Z arriba) → three.js (Y arriba). */}
      <group ref={world} rotation={[-Math.PI / 2, 0, 0]}>
        <PostureGroup q={posture.q} pivot={posture.pivot} lift={posture.lift}>
          {parts.map((p) => {
            const common = {
              part: p,
              color: colorOf(p),
              selected: p.id === props.selectedId,
              dimmed: props.selectedId !== null && p.id !== props.selectedId,
              hovered: p.id === props.hoveredId,
              ghost: props.ghost,
              // Al soltar las flechas, el clic cae en la pieza de debajo: no cambia la selección.
              onSelect: (id: number) => {
                if (!props.dragGuard.current) props.onSelect(id);
              },
              onHover: props.onHover,
            };
            return (
              <DampedGroup
                key={p.id}
                position={props.offsets?.get(p.id) ?? ZERO}
                hold={dragging && p.id === moveId}
                groupRef={{
                  get current() {
                    return partRefs.current.get(p.id) ?? null;
                  },
                  set current(g: THREE.Group | null) {
                    if (g) partRefs.current.set(p.id, g);
                    else partRefs.current.delete(p.id);
                  },
                }}
              >
                {floating ? (
                  // Flotando, la parte sumergida se tiñe de azul: la línea de flotación se ve
                  // sobre el casco.
                  <>
                    <PartMesh {...common} clip={ABOVE_WATER} />
                    <PartMesh {...common} clip={BELOW_WATER} underwater />
                  </>
                ) : (
                  <PartMesh {...common} clip={undefined} />
                )}
              </DampedGroup>
            );
          })}
          {moveCenter && (
            <group
              ref={(g) => {
                handle.current = g;
                setHandleReady(g !== null);
              }}
            >
              {!moveCenter.visible && (
                // Componente sin pieza 3D: una esfera en su CG para ver qué se mueve.
                <mesh renderOrder={11}>
                  <sphereGeometry args={[marker * 1.3, 20, 14]} />
                  <meshBasicMaterial color="#fd7e14" depthTest={false} transparent opacity={0.9} />
                </mesh>
              )}
            </group>
          )}
          {(props.extras ?? []).map((piece) => (
            <ExtraMesh key={piece.key} piece={piece} minSide={bounds.size * 0.02} />
          ))}
          {props.cg && props.cb && <CgCbLine cg={props.cg} cb={props.cb} cgRef={cgRef} cbRef={cbRef} />}
          {props.cg && (
            <DampedGroup position={props.cg} groupRef={cgRef}>
              <mesh renderOrder={10}>
                <sphereGeometry args={[marker, 20, 14]} />
                <meshBasicMaterial color="#111111" depthTest={false} />
              </mesh>
              <Label position={[0, 0, -marker * 2.6]} text="CG" color="#111" />
            </DampedGroup>
          )}
          {props.cb && (
            <DampedGroup position={props.cb} groupRef={cbRef}>
              <mesh renderOrder={10}>
                <sphereGeometry args={[marker, 20, 14]} />
                <meshBasicMaterial color="#1c7ed6" depthTest={false} />
              </mesh>
              <Label position={[0, 0, marker * 2.6]} text="CB" color="#1c7ed6" />
            </DampedGroup>
          )}
          {arrows && <DampedGroup position={arrows.at} groupRef={buoyancyAnchor} />}
          {/* Ejes del ROV en su origen */}
          <Line points={[[0, 0, 0], [axis, 0, 0]]} color="#e03131" lineWidth={2} />
          <Line points={[[0, 0, 0], [0, axis, 0]]} color="#2f9e44" lineWidth={2} />
          <Line points={[[0, 0, 0], [0, 0, axis]]} color="#1971c2" lineWidth={2} />
          <Label position={[axis * 1.15, 0, 0]} text="X proa" color="#e03131" />
          <Label position={[0, axis * 1.15, 0]} text="Y babor" color="#2f9e44" />
          <Label position={[0, 0, axis * 1.15]} text="Z arriba" color="#1971c2" />
        </PostureGroup>
        {arrows && (
          <>
            <ForceArrow
              follow={buoyancyAnchor}
              world={world}
              down={false}
              length={arrows.buoyancyLength}
              color={BUOYANCY_COLOR}
              label={arrows.buoyancyLabel}
            />
            <ForceArrow
              follow={cgRef}
              world={world}
              down
              length={arrows.weightLength}
              color={WEIGHT_COLOR}
              label={arrows.weightLabel}
            />
          </>
        )}
        {floating ? (
          <mesh position={[bounds.center.x, bounds.center.y, 0]} renderOrder={5}>
            <planeGeometry args={[bounds.size * 3, bounds.size * 3]} />
            <meshStandardMaterial color="#4dabf7" transparent opacity={0.22} side={THREE.DoubleSide} depthWrite={false} />
          </mesh>
        ) : (
          <gridHelper
            args={[bounds.size * 2, 20, "#adb5bd", "#dee2e6"]}
            rotation={[Math.PI / 2, 0, 0]}
            position={[bounds.center.x, bounds.center.y, bounds.box.min.z - bounds.size * 0.05]}
          />
        )}
      </group>
      {props.move && handleReady && handle.current && moveCenter && moveId !== null && (
        // En la raíz de la escena: el gizmo lee la posición y el giro de la pieza en el mundo y,
        // en «local», sus flechas van en los ejes del ROV aunque esté inclinado.
        <TransformControls
          object={handle.current}
          mode="translate"
          space="local"
          size={1.1}
          translationSnap={props.move.snapM}
          onMouseDown={() => {
            props.dragGuard.current = true;
            setDragging(true);
            props.move?.onDragChange(true);
          }}
          onMouseUp={() => {
            setDragging(false);
            props.move?.onDragChange(false);
            window.setTimeout(() => {
              props.dragGuard.current = false;
            }, 250);
          }}
          onObjectChange={() => {
            const h = handle.current;
            if (!h) return;
            const c = moveCenter.center;
            const shift: Vec = [h.position.x - c.x, h.position.y - c.y, h.position.z - c.z];
            partRefs.current.get(moveId)?.position.set(...shift);
            props.move?.onMove(moveId, shift);
          }}
        />
      )}
    </>
  );
}

/** Línea CG–CB que sigue a los dos marcadores mientras se mueven. */
function CgCbLine(props: {
  cg: Vec;
  cb: Vec;
  cgRef: React.RefObject<THREE.Group | null>;
  cbRef: React.RefObject<THREE.Group | null>;
}) {
  const ref = useRef<{ geometry: { setPositions: (p: number[]) => void } } | null>(null);
  useFrame(() => {
    const a = props.cgRef.current?.position;
    const b = props.cbRef.current?.position;
    if (a && b && ref.current) ref.current.geometry.setPositions([a.x, a.y, a.z, b.x, b.y, b.z]);
  });
  return (
    <Line
      ref={ref as never}
      points={[props.cg, props.cb]}
      color="#1c7ed6"
      lineWidth={2}
      depthTest={false}
    />
  );
}

export default function RovViewer3D(props: ViewerProps & { height: number }) {
  // Al soltar las flechas, el navegador manda un clic que no da en ninguna pieza: no debe
  // quitar la selección.
  const dragGuard = useRef(false);
  return (
    <Canvas
      style={{ height: props.height, background: "linear-gradient(#f8f9fa, #e9ecef)" }}
      camera={{ fov: 40, position: [1, 0.7, 1.3] }}
      onPointerMissed={() => {
        if (!dragGuard.current) props.onSelect(null);
      }}
      onCreated={({ gl }) => {
        gl.localClippingEnabled = true;
      }}
      dpr={[1, 2]}
    >
      <ambientLight intensity={0.55} />
      <hemisphereLight args={["#ffffff", "#b0b8c4", 0.6]} />
      <directionalLight position={[3, 5, 2]} intensity={1.1} />
      <directionalLight position={[-3, 2, -2]} intensity={0.35} />
      <Scene {...props} dragGuard={dragGuard} />
      <OrbitControls makeDefault enableDamping dampingFactor={0.15} />
    </Canvas>
  );
}
