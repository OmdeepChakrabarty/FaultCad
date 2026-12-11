import { useEffect, useMemo, useState } from "react";
import { Edges } from "@react-three/drei";
import type { AssemblyManifest, BoundingBox, ManifestPart } from "@faultcad/ir";
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { FAULT_COLORS, type FaultRole } from "../state/useFaultStore.js";

export interface CutawayState {
  xEnabled: boolean;
  yEnabled: boolean;
  zEnabled: boolean;
  xRatio: number;
  yRatio: number;
  zRatio: number;
  housingOnly: boolean;
}

interface LoadedPartMesh {
  part: ManifestPart;
  geometry: THREE.BufferGeometry;
  basePosition: [number, number, number];
  quaternion: [number, number, number, number];
}

interface MachineModelProps {
  machineId: string;
  manifest: AssemblyManifest;
  selectedPartId: string | null;
  isolated: boolean;
  faultRoles: Map<string, FaultRole>;
  onSelectPart: (partId: string | null) => void;
  explodeFactor: number;
  cutaway: CutawayState;
}

function lerpBound(box: BoundingBox, axis: 0 | 1 | 2, ratio: number): number {
  const min = box.min[axis] - 2;
  const max = box.max[axis] + 2;
  return min + (max - min) * ratio;
}

export function MachineModel({
  machineId,
  manifest,
  selectedPartId,
  isolated,
  faultRoles,
  onSelectPart,
  explodeFactor,
  cutaway,
}: MachineModelProps) {
  const [loadedParts, setLoadedParts] = useState<LoadedPartMesh[]>([]);

  const partMap = useMemo(() => {
    return new Map(manifest.parts.map((p) => [p.partId, p]));
  }, [manifest.parts]);

  const clippingPlanes = useMemo(() => {
    const planes: THREE.Plane[] = [];
    if (cutaway.xEnabled) {
      planes.push(
        new THREE.Plane(
          new THREE.Vector3(-1, 0, 0),
          lerpBound(manifest.boundingBox, 0, cutaway.xRatio),
        ),
      );
    }
    if (cutaway.yEnabled) {
      planes.push(
        new THREE.Plane(
          new THREE.Vector3(0, -1, 0),
          lerpBound(manifest.boundingBox, 1, cutaway.yRatio),
        ),
      );
    }
    if (cutaway.zEnabled) {
      planes.push(
        new THREE.Plane(
          new THREE.Vector3(0, 0, -1),
          lerpBound(manifest.boundingBox, 2, cutaway.zRatio),
        ),
      );
    }
    return planes;
  }, [manifest.boundingBox, cutaway]);

  useEffect(() => {
    let cancelled = false;
    setLoadedParts([]);
    const loader = new GLTFLoader();

    loader.load(
      `/machines/${machineId}/model.glb`,
      (gltf) => {
        if (cancelled) return;
        const collected: LoadedPartMesh[] = [];
        gltf.scene.traverse((obj) => {
          if (!(obj instanceof THREE.Mesh)) return;
          const partId = obj.name || obj.parent?.name || "";
          const spec = partMap.get(partId);
          if (!spec) return;
          collected.push({
            part: spec,
            geometry: obj.geometry,
            basePosition: [obj.position.x, obj.position.y, obj.position.z],
            quaternion: [
              obj.quaternion.x,
              obj.quaternion.y,
              obj.quaternion.z,
              obj.quaternion.w,
            ],
          });
        });
        setLoadedParts(collected);
      },
      undefined,
      (err) => {
        console.error(`Failed to load /machines/${machineId}/model.glb`, err);
      },
    );

    return () => {
      cancelled = true;
    };
  }, [machineId, partMap]);

  const hasFaultActive = faultRoles.size > 0;

  return (
    <group>
      {loadedParts.map(({ part, geometry, basePosition, quaternion }) => {
        const isSelected = selectedPartId === part.partId;
        const faultRole = faultRoles.get(part.partId);
        const isUnaffectedInFault = hasFaultActive && faultRole === "unaffected";
        const isDimmedBySelection = selectedPartId !== null && !isSelected && !hasFaultActive;
        const isDimmed = isUnaffectedInFault || (isolated && !isSelected && faultRole === "unaffected") || isDimmedBySelection;

        const dimOpacity = isolated && !isSelected ? 0.08 : isUnaffectedInFault ? 0.2 : 0.3;

        const orderScale = 1 + 0.15 * part.explodeOrder;
        const pos: [number, number, number] = [
          basePosition[0] + explodeFactor * orderScale * part.explodeVector[0],
          basePosition[1] + explodeFactor * orderScale * part.explodeVector[1],
          basePosition[2] + explodeFactor * orderScale * part.explodeVector[2],
        ];

        const color =
          hasFaultActive && faultRole
            ? FAULT_COLORS[faultRole]
            : isSelected
              ? "#FFE500"
              : (part.colorHex ?? "#6c93b5");

        const appliesCutaway =
          clippingPlanes.length > 0 &&
          (!cutaway.housingOnly || Boolean(part.cutawayGroup));

        return (
          <mesh
            key={`${machineId}:${part.partId}`}
            name={part.partId}
            geometry={geometry}
            position={pos}
            quaternion={quaternion}
            onClick={(e) => {
              e.stopPropagation();
              onSelectPart(isSelected ? null : part.partId);
            }}
          >
            <meshLambertMaterial
              color={color}
              transparent={isDimmed}
              opacity={isDimmed ? dimOpacity : 1}
              depthWrite={!isDimmed}
              side={appliesCutaway ? THREE.DoubleSide : THREE.FrontSide}
              clippingPlanes={appliesCutaway ? clippingPlanes : []}
              clipShadows={appliesCutaway}
            />
            {(!isolated || isSelected || (hasFaultActive && faultRole !== "unaffected")) && (
              <Edges
                threshold={18}
                color="#111111"
                clippingPlanes={appliesCutaway ? clippingPlanes : []}
                clipping={appliesCutaway}
              />
            )}
          </mesh>
        );
      })}
    </group>
  );
}
