"use client";
import { RoundedBox } from "@react-three/drei";
import { Canvas, useFrame } from "@react-three/fiber";
import { useRef } from "react";
import type { Group } from "three";
import type { EngineState } from "./engine-state";

const AMBER = "#f0a020", RED = "#d84040", BLUE = "#2f7dff";

function Stack({ state }: { state: EngineState }) {
  const base = useRef<Group>(null), core = useRef<Group>(null), glass = useRef<Group>(null);
  const spread = state === "working" ? 0.95 : state === "verified" || state === "compensated" ? 0.42 : 0.6;
  useFrame(({ clock }) => {
    const bob = state === "approval" || state === "escalated" ? 0 : Math.sin(clock.elapsedTime * 1.1) * 0.05;
    [[base, -spread], [core, 0], [glass, spread]].forEach(([r, y]) => {
      const g = (r as typeof base).current;
      if (g) g.position.y += ((y as number) + bob - g.position.y) * 0.08;
    });
  });
  const shield = state === "failed" ? RED : state === "approval" || state === "escalated" || state === "compensated" ? AMBER : BLUE;
  return (
    <group rotation={[0.55, 0.78, 0]}>
      <group ref={base}><RoundedBox args={[2.4, 0.28, 2.4]} radius={0.12}><meshStandardMaterial color="#c9ced8" metalness={0.85} roughness={0.38} /></RoundedBox></group>
      <group ref={core}><RoundedBox args={[2.2, 0.22, 2.2]} radius={0.1}><meshStandardMaterial color={state === "failed" ? RED : BLUE} emissive={BLUE} emissiveIntensity={state === "working" ? 0.8 : 0.15} metalness={0.2} roughness={0.3} /></RoundedBox></group>
      <group ref={glass}>
        <RoundedBox args={[2.2, 0.16, 2.2]} radius={0.07}><meshPhysicalMaterial color="#dce8ff" transparent opacity={0.45} roughness={0.05} clearcoat={1} /></RoundedBox>
        <mesh position={[0, 0.18, 0]}><cylinderGeometry args={[0.55, 0.5, 0.18, 6]} /><meshStandardMaterial color={shield} metalness={0.3} roughness={0.25} /></mesh>
        <mesh position={[-0.13, 0.3, 0.05]} rotation={[0, 0.75, 0]}><boxGeometry args={[0.09, 0.05, 0.28]} /><meshStandardMaterial color="white" /></mesh>
        <mesh position={[0.08, 0.3, -0.02]} rotation={[0, -0.8, 0]}><boxGeometry args={[0.09, 0.05, 0.52]} /><meshStandardMaterial color="white" /></mesh>
      </group>
    </group>
  );
}

export default function Engine3D({ state }: { state: EngineState }) {
  return (
    <div className="engine3d" role="img" aria-label={`Verification engine: ${state}`}>
      <Canvas dpr={[1, 1.75]} camera={{ position: [0, 0, 6], fov: 38 }}>
        <ambientLight intensity={0.9} /><directionalLight position={[3, 5, 4]} intensity={2.2} /><directionalLight position={[-4, 1, 2]} intensity={0.6} color="#9cc4ff" />
        <Stack state={state} />
      </Canvas>
    </div>
  );
}
