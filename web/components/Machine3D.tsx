"use client";
import { Environment, Lightformer } from "@react-three/drei";
import { Canvas, useFrame } from "@react-three/fiber";
import type { MotionValue } from "framer-motion";
import { useInView, useReducedMotion } from "framer-motion";
import { useEffect, useMemo, useRef, useState } from "react";
import { CanvasTexture, Color, ExtrudeGeometry, Group, MathUtils, Mesh, MeshPhysicalMaterial, Path, PerspectiveCamera, Shape, SRGBColorSpace, Vector3 } from "three";

/** One ticket falling through four gates. Everything is drawn from `progress`:
 *  0 closed, 1 preview, 2 approval, 3 second check, 4 ledger, 5 closed again. */
export type Tone = "calm" | "waiting" | "wrong";
const BLUE = "#2f6fdb", AMBER = "#ff9f0a", RED = "#ff453a", GREEN = "#30d158";
const { lerp, damp, clamp, smoothstep } = MathUtils;

function outline<T extends Path>(path: T, size: number, r: number): T {
  const h = size / 2;
  path.moveTo(-h + r, -h); path.lineTo(h - r, -h); path.quadraticCurveTo(h, -h, h, -h + r); path.lineTo(h, h - r); path.quadraticCurveTo(h, h, h - r, h);
  path.lineTo(-h + r, h); path.quadraticCurveTo(-h, h, -h, h - r); path.lineTo(-h, -h + r); path.quadraticCurveTo(-h, -h, -h + r, -h);
  return path;
}
/** A flat rounded square, with a rounded square opening when `hole` is given. */
function plate(size: number, r: number, height: number, hole = 0) {
  const shape = outline(new Shape(), size, r);
  if (hole) shape.holes.push(outline(new Path(), hole, r * hole / size));
  const g = new ExtrudeGeometry(shape, { depth: height, bevelEnabled: true, bevelSize: 0.05, bevelThickness: 0.05, bevelSegments: 5, curveSegments: 20 });
  return g.rotateX(-Math.PI / 2).translate(0, -height / 2, 0);
}

function ticketFace(ghost: boolean) {
  const c = Object.assign(document.createElement("canvas"), { width: 512, height: 512 });
  const g = c.getContext("2d")!;
  const say = (text: string, y: number, font: string, fill: string) => { g.font = `${font} -apple-system, "Helvetica Neue", sans-serif`; g.fillStyle = fill; g.fillText(text, 52, y); };
  g.fillStyle = ghost ? "#2f6fdb" : "#ffffff"; g.fillRect(0, 0, 512, 512);
  const [strong, soft] = ghost ? ["#ffffff", "#d3e3ff"] : ["#1d1d1f", "#86868b"];
  say(ghost ? "Preview" : "T-0142", 110, "600 44px", soft);
  say(ghost ? "Assignee" : "Dock not", 210, "600 66px", strong);
  say(ghost ? "becomes Maya" : "charging", 285, "600 62px", strong);
  say(ghost ? "Nothing written yet" : "Assign to Maya", 420, "500 40px", ghost ? soft : BLUE);
  const t = new CanvasTexture(c);
  t.colorSpace = SRGBColorSpace; t.anisotropy = 8;
  return t;
}

function Ticket({ ghost = false }: { ghost?: boolean }) {
  const [body, face] = useMemo(() => [plate(1.02, 0.2, 0.05), ticketFace(ghost)], [ghost]);
  useEffect(() => () => { body.dispose(); face.dispose(); }, [body, face]);
  return (
    <>
      <mesh geometry={body}><meshPhysicalMaterial color={ghost ? BLUE : "#ffffff"} roughness={0.3} clearcoat={1} transparent={ghost} opacity={ghost ? 0.85 : 1} /></mesh>
      <mesh position={[0, 0.082, 0]} rotation={[-Math.PI / 2, 0, 0]}><planeGeometry args={[0.92, 0.92]} /><meshBasicMaterial map={face} toneMapped={false} transparent={ghost} opacity={ghost ? 0.9 : 1} /></mesh>
    </>
  );
}

type Shot = { eye: [number, number, number]; gate: number; side: number };
// eye is relative to the gate being looked at; side is where the model sits so the words get the other half
const SHOTS: Shot[] = [
  { eye: [6.9, 6.0, 9.1], gate: 1.5, side: 0 },
  { eye: [-3.0, 4.2, 5.8], gate: 0, side: -0.25 },
  { eye: [3.8, 2.5, 6.2], gate: 1, side: 0.26 },
  { eye: [-3.9, 2.7, 6.0], gate: 2, side: -0.26 },
  { eye: [-2.2, 3.4, 7.6], gate: 3, side: 0.17 },
  { eye: [6.9, 5.8, 9.1], gate: 1.5, side: 0 },
];
/** Rests on each gate, then moves: the words are readable while nothing travels. */
const settle = (p: number) => { const i = Math.floor(p); return i + smoothstep(p - i, 0.28, 0.72); };

function Scene({ progress, follow, tone, still }: { progress: MotionValue<number>; follow: boolean; tone: Tone; still: boolean }) {
  const gates = useRef<(Group | null)[]>([]), ticket = useRef<Group>(null), ghost = useRef<Group>(null), twin = useRef<Group>(null);
  const blocks = useRef<(Mesh | null)[]>([]), ring = useRef<MeshPhysicalMaterial>(null), glow = useRef<MeshPhysicalMaterial>(null), all = useRef<Group>(null);
  const at = useRef(0), look = useMemo(() => new Vector3(), []), eye = useMemo(() => new Vector3(), []), color = useMemo(() => new Color(), []);
  const geo = useMemo(() => ({ frame: plate(3, 0.72, 0.16, 1.5), ring: plate(1.78, 0.42, 0.05, 1.56), base: plate(3, 0.72, 0.3), tray: plate(1.4, 0.34, 0.02) }), []);
  useEffect(() => () => Object.values(geo).forEach((g) => g.dispose()), [geo]);

  useFrame(({ camera, size, clock }, dt) => {
    const target = still ? Math.round(progress.get()) : settle(clamp(progress.get(), 0, 5));
    at.current = still ? target : damp(at.current, target, 7, Math.min(dt, 0.05));
    const p = at.current, open = follow ? Math.min(smoothstep(p, 0, 0.8), 1 - smoothstep(p, 4.2, 5)) : 1;
    const gap = lerp(0.42, follow ? 2.3 : 1.25, open), y = (gate: number) => (1.5 - gate) * gap;
    const idle = still ? 0 : Math.sin(clock.elapsedTime * 1.1) * 0.05;

    gates.current.forEach((g, i) => { if (g) g.position.y = y(i); });
    if (ticket.current) {
      const g = clamp(p, 0, 4) - 1;
      ticket.current.position.y = p < 1 ? lerp(y(0) + (follow ? 0.6 : 1.2) + idle * 2, y(0), smoothstep(p, 0.1, 1)) : y(g) + (g > 2 ? (g - 2) * 0.27 : 0);
      ticket.current.rotation.y = follow ? lerp(0.35, 0, smoothstep(p, 0, 1)) : 0;
    }
    // preview: a blue copy lifts off the ticket to show the change, then folds back into it
    const lift = clamp(1 - Math.abs(p - 1) * 2.2, 0, 1);
    ghost.current?.position.set(0, y(0) + 0.1 + lift * 0.75, 0); ghost.current?.scale.setScalar(0.001 + smoothstep(lift, 0, 0.5));
    // second check: an independent copy arrives from the side and has to line up
    const meet = clamp(1 - Math.abs(p - 3) * 2.2, 0, 1);
    twin.current?.position.set(tone === "wrong" ? 0.7 : (1 - meet) * 1.6, y(2) + 0.42, tone === "wrong" ? -0.25 : 0); twin.current?.scale.setScalar(0.001 + smoothstep(meet, 0, 0.6));
    if (twin.current) twin.current.rotation.y = tone === "wrong" ? 0.4 : 0;
    if (ring.current) {
      const held = tone === "waiting" || (follow && p > 1.4 && p < 2.12);
      color.set(held ? AMBER : p > 2 ? GREEN : "#8e8e93"); ring.current.emissive.lerp(color, 0.12); ring.current.color.copy(ring.current.emissive).multiplyScalar(0.45);
      ring.current.emissiveIntensity = held ? (still ? 1 : 0.62 + Math.sin(clock.elapsedTime * 3) * 0.25) : p > 2 ? 0.45 : 0.3;
    }
    if (glow.current) { color.set(tone === "wrong" ? RED : BLUE); glow.current.color.lerp(color, 0.12); glow.current.emissive.lerp(color, 0.12); glow.current.emissiveIntensity = tone === "wrong" ? 0.25 : 0.12 + meet * 0.2; }
    blocks.current.forEach((b, i) => { if (b) b.scale.setScalar(0.001 + smoothstep((p - 3.25 - i * 0.09) * 3, 0, 1) * open); });
    if (all.current) all.current.rotation.y = follow && !still ? Math.sin(clock.elapsedTime * 0.3) * 0.08 * (1 - open) : 0;

    const cam = camera as PerspectiveCamera, narrow = size.width < 820;
    if (follow) {
      const i = Math.min(4, Math.floor(p)), f = p - i, a = SHOTS[i], b = SHOTS[i + 1], far = narrow ? 1.35 : 1;
      look.set(0, lerp(y(a.gate), y(b.gate), f), 0);
      eye.set(lerp(a.eye[0], b.eye[0], f), lerp(a.eye[1], b.eye[1], f), lerp(a.eye[2], b.eye[2], f)).multiplyScalar(far).add(look);
      const ends = Math.max(1 - p, p - 4, 0); // closed views sit low, under the headline
      const x = narrow ? 0 : lerp(a.side, b.side, f), down = narrow ? lerp(-0.2, 0.22, clamp(ends, 0, 1)) : clamp(ends, 0, 1) * 0.25;
      cam.setViewOffset(size.width, size.height, -x * size.width, -down * size.height, size.width, size.height);
    } else { look.set(0, 0.15, 0); eye.set(5.2, 3.5, 7).multiplyScalar(size.width < 420 ? 1.15 : 1); }
    cam.position.copy(eye); cam.lookAt(look);
  });

  return (
    <>
      <ambientLight intensity={0.35} /><directionalLight position={[4, 8, 5]} intensity={1.6} />
      <Environment resolution={256} frames={1}>
        <Lightformer form="rect" intensity={3} position={[0, 6, 0]} rotation={[Math.PI / 2, 0, 0]} scale={[7, 4, 1]} />
        <Lightformer form="rect" intensity={2} position={[-6, 1, 2]} rotation={[0, Math.PI / 2, 0]} scale={[8, 1.6, 1]} />
        <Lightformer form="rect" intensity={1.6} position={[6, 2, 1]} rotation={[0, -Math.PI / 2, 0]} scale={[6, 3, 1]} color="#cfe0ff" />
        <Lightformer form="rect" intensity={1.5} position={[-2, 5, -7]} rotation={[0.5, 0, 0]} scale={[12, 5, 1]} color="#dfe9ff" />
        <Lightformer form="rect" intensity={1.2} position={[0, 1, 7]} rotation={[0, Math.PI, 0]} scale={[9, 1.2, 1]} />
      </Environment>
      <group ref={all}>
        <group ref={(g) => { gates.current[0] = g; }}><mesh geometry={geo.frame}><meshPhysicalMaterial color="#dbe8ff" transparent opacity={0.5} roughness={0.06} clearcoat={1} /></mesh></group>
        <group ref={(g) => { gates.current[1] = g; }}>
          <mesh geometry={geo.frame}><meshPhysicalMaterial color="#f5f5f7" roughness={0.32} metalness={0.1} clearcoat={0.6} /></mesh>
          <mesh geometry={geo.ring} position={[0, 0.13, 0]}><meshPhysicalMaterial ref={ring} color="#8e8e93" emissive="#8e8e93" emissiveIntensity={0.1} roughness={0.3} /></mesh>
        </group>
        <group ref={(g) => { gates.current[2] = g; }}><mesh geometry={geo.frame}><meshPhysicalMaterial ref={glow} color={BLUE} emissive={BLUE} emissiveIntensity={0.12} roughness={0.22} metalness={0.25} clearcoat={1} /></mesh></group>
        <group ref={(g) => { gates.current[3] = g; }}>
          <mesh geometry={geo.base}><meshPhysicalMaterial color="#c7cad1" metalness={0.95} roughness={0.3} /></mesh>
          <mesh geometry={geo.tray} position={[0, 0.2, 0]}><meshPhysicalMaterial color="#3a3a3c" metalness={0.7} roughness={0.45} /></mesh>
          {[0, 1, 2, 3, 4].map((i) => (
            <mesh key={i} ref={(b) => { blocks.current[i] = b; }} position={[2.05 + i * 0.62, 0, 0]}>
              <boxGeometry args={[0.46, 0.3, 0.9]} /><meshPhysicalMaterial color={i ? "#d1d1d6" : BLUE} metalness={i ? 0.9 : 0.3} roughness={0.28} clearcoat={1} />
              <mesh position={[-0.31, 0, 0]}><boxGeometry args={[0.18, 0.07, 0.16]} /><meshPhysicalMaterial color="#8e8e93" metalness={0.9} roughness={0.35} /></mesh>
            </mesh>
          ))}
        </group>
        <group ref={ticket}><Ticket /></group>
        <group ref={ghost}><Ticket ghost /></group>
        <group ref={twin}><mesh geometry={geo.tray} scale={0.76}><meshPhysicalMaterial color={tone === "wrong" ? RED : "#9cc2ff"} transparent opacity={0.6} roughness={0.1} clearcoat={1} /></mesh></group>
      </group>
    </>
  );
}

export default function Machine3D({ progress, follow = false, tone = "calm", label }: { progress: MotionValue<number>; follow?: boolean; tone?: Tone; label: string }) {
  const box = useRef<HTMLDivElement>(null), seen = useInView(box, { margin: "200px" }), still = !!useReducedMotion();
  const [works] = useState(() => { try { return !!document.createElement("canvas").getContext("webgl2"); } catch { return false; } });
  return (
    <div ref={box} role="img" aria-label={label} style={{ width: "100%", height: "100%" }}>
      {works && <Canvas frameloop={seen ? "always" : "never"} dpr={[1, 1.75]} camera={{ position: [5.6, 5, 7.4], fov: 32 }}><Scene progress={progress} follow={follow} tone={tone} still={still} /></Canvas>}
    </div>
  );
}
