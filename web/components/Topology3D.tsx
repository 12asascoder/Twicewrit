"use client";
import { Line, OrbitControls, RoundedBox } from "@react-three/drei";
import { Canvas } from "@react-three/fiber";
import { useEffect, useMemo } from "react";
import { CanvasTexture } from "three";

/** Drawn on a local canvas: drei's Html crashes on unmount here, and its Text downloads a font. */
function Label({ text }: { text: string }) {
  const texture = useMemo(() => {
    const c = Object.assign(document.createElement("canvas"), { width: 512, height: 64 });
    const g = c.getContext("2d")!;
    Object.assign(g, { font: "600 34px -apple-system, sans-serif", textAlign: "center", textBaseline: "middle", fillStyle: "#7d8aa5" });
    g.fillText(text, 256, 32, 500);
    return new CanvasTexture(c);
  }, [text]);
  useEffect(() => () => texture.dispose(), [texture]);
  return <sprite position={[0, 0.55, 0]} scale={[2.6, 0.325, 1]}><spriteMaterial map={texture} depthTest={false} /></sprite>;
}

/** Drawn only from what gateways last reported: nothing here is decorative traffic. */
export type Node = { id: string; label: string; state: string; x: number; y: number; z: number };

export const COLOR: Record<string, string> = { online: "#32d583", origin: "#5ba7ff", ACTIVE: "#a78bfa", READY: "#6d5fa8", offline: "#8a93a5", QUARANTINED: "#f5b942", FAILED: "#ff5f67", INITIALIZING: "#f5b942" };

export default function Topology3D({ nodes, links }: { nodes: Node[]; links: [string, string][] }) {
  const at = (id: string) => { const n = nodes.find((n) => n.id === id)!; return [n.x, n.y, n.z] as [number, number, number]; };
  return (
    <div style={{ height: 340 }} role="img" aria-label="Infrastructure topology; the list below has the same information">
      <Canvas frameloop="demand" dpr={[1, 1.75]} camera={{ position: [0, 5, 9], fov: 40 }}>
        <ambientLight intensity={1} /><directionalLight position={[3, 6, 4]} intensity={2} />
        {links.map(([a, b]) => <Line key={a + b} points={[at(a), at(b)]} color="#8aa0c8" lineWidth={1} />)}
        {nodes.map((n) => (
          <group key={n.id} position={[n.x, n.y, n.z]}>
            <RoundedBox args={[0.9, 0.32, 0.9]} radius={0.08}><meshStandardMaterial color={COLOR[n.state] ?? "#8a93a5"} metalness={0.45} roughness={0.35} /></RoundedBox>
            <Label text={n.label} />
          </group>
        ))}
        <OrbitControls enablePan={false} minDistance={5} maxDistance={18} />
      </Canvas>
    </div>
  );
}
