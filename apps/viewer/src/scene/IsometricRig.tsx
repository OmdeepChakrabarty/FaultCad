import { type ComponentRef, useEffect, useMemo, useRef } from "react";
import { OrbitControls, OrthographicCamera } from "@react-three/drei";
import { useThree } from "@react-three/fiber";
import type { BoundingBox } from "@faultcad/ir";
import type * as THREE from "three";

export type CameraPreset = "iso" | "front" | "side" | "top";

interface IsometricRigProps {
  boundingBox: BoundingBox;
  preset: CameraPreset;
  presetTrigger: number;
}

const PRESET_DIRS: Record<CameraPreset, [number, number, number]> = {
  iso: [1, 1, 1],
  front: [0, 0, 1],
  side: [1, 0, 0],
  top: [0, 1, 0],
};

export function IsometricRig({
  boundingBox,
  preset,
  presetTrigger,
}: IsometricRigProps) {
  const camRef = useRef<THREE.OrthographicCamera>(null);
  const controlsRef = useRef<ComponentRef<typeof OrbitControls>>(null);
  const { size } = useThree();

  const { center, span } = useMemo(() => {
    const cx = (boundingBox.min[0] + boundingBox.max[0]) / 2;
    const cy = (boundingBox.min[1] + boundingBox.max[1]) / 2;
    const cz = (boundingBox.min[2] + boundingBox.max[2]) / 2;
    const dx = boundingBox.max[0] - boundingBox.min[0];
    const dy = boundingBox.max[1] - boundingBox.min[1];
    const dz = boundingBox.max[2] - boundingBox.min[2];
    const maxSpan = Math.max(dx, dy, dz, 50);
    return { center: [cx, cy, cz] as [number, number, number], span: maxSpan };
  }, [boundingBox]);

  useEffect(() => {
    const cam = camRef.current;
    const controls = controlsRef.current;
    if (!cam || !controls) return;

    const dir = PRESET_DIRS[preset];
    const len = Math.hypot(dir[0], dir[1], dir[2]) || 1;
    const dist = span * 3;
    cam.position.set(
      center[0] + (dir[0] / len) * dist,
      center[1] + (dir[1] / len) * dist,
      center[2] + (dir[2] / len) * dist,
    );
    cam.up.set(0, preset === "top" ? -1 : 1, preset === "top" ? 0 : 0);
    cam.zoom = Math.min(size.width, size.height) / (span * 1.65);
    cam.updateProjectionMatrix();

    controls.target.set(center[0], center[1], center[2]);
    controls.update();
  }, [center, span, preset, presetTrigger, size.width, size.height]);

  return (
    <>
      <OrthographicCamera
        ref={camRef}
        makeDefault
        near={-span * 10}
        far={span * 20}
        position={[center[0] + span * 2, center[1] + span * 2, center[2] + span * 2]}
      />
      <OrbitControls
        ref={controlsRef}
        enableDamping
        dampingFactor={0.08}
        target={center}
      />
    </>
  );
}
