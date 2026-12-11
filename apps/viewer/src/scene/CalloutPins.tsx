import { useRef } from "react";
import { useFrame, useThree } from "@react-three/fiber";
import type { BoundingBox, ManifestPart } from "@faultcad/ir";
import * as THREE from "three";
import { FAULT_COLORS, type FaultRole } from "../state/useFaultStore.js";

export interface ProjectedPin {
  partId: string;
  label: string;
  x: number;
  y: number;
  visible: boolean;
}

export interface ProjectedSceneState {
  pins: ProjectedPin[];
  modelBox: { minX: number; maxX: number; minY: number; maxY: number };
  viewport: { width: number; height: number };
}

interface CalloutProjectorProps {
  parts: ManifestPart[];
  boundingBox: BoundingBox;
  explodeFactor: number;
  enabled: boolean;
  onUpdate: (state: ProjectedSceneState) => void;
}

export function CalloutProjector({
  parts,
  boundingBox,
  explodeFactor,
  enabled,
  onUpdate,
}: CalloutProjectorProps) {
  const { camera, size } = useThree();
  const prevSigRef = useRef<string>("");
  const tempVec = useRef(new THREE.Vector3());

  useFrame(() => {
    if (!enabled) {
      if (prevSigRef.current !== "off") {
        prevSigRef.current = "off";
        onUpdate({
          pins: [],
          modelBox: { minX: 0, maxX: 0, minY: 0, maxY: 0 },
          viewport: { width: size.width, height: size.height },
        });
      }
      return;
    }

    const pins: ProjectedPin[] = [];
    let minX = Infinity;
    let maxX = -Infinity;
    let minY = Infinity;
    let maxY = -Infinity;

    // Expand projected 2D model bounding box across all 8 corners of assembly boundingBox
    // (padded slightly when exploded) so perimeter callouts never overlap 3D geometry.
    const [bMinX, bMinY, bMinZ] = boundingBox.min;
    const [bMaxX, bMaxY, bMaxZ] = boundingBox.max;
    const pad = explodeFactor * 35;
    const corners: Array<[number, number, number]> = [
      [bMinX - pad, bMinY - pad, bMinZ - pad],
      [bMinX - pad, bMinY - pad, bMaxZ + pad],
      [bMinX - pad, bMaxY + pad, bMinZ - pad],
      [bMinX - pad, bMaxY + pad, bMaxZ + pad],
      [bMaxX + pad, bMinY - pad, bMinZ - pad],
      [bMaxX + pad, bMinY - pad, bMaxZ + pad],
      [bMaxX + pad, bMaxY + pad, bMinZ - pad],
      [bMaxX + pad, bMaxY + pad, bMaxZ + pad],
    ];

    for (const [cx, cy, cz] of corners) {
      tempVec.current.set(cx, cy, cz).project(camera);
      const sx = (tempVec.current.x * 0.5 + 0.5) * size.width;
      const sy = (-tempVec.current.y * 0.5 + 0.5) * size.height;
      if (sx < minX) minX = sx;
      if (sx > maxX) maxX = sx;
      if (sy < minY) minY = sy;
      if (sy > maxY) maxY = sy;
    }

    let sig = `${Math.round(minX)},${Math.round(maxX)}|`;

    for (const part of parts) {
      const orderScale = 1 + 0.15 * part.explodeOrder;
      const ax =
        part.callout.anchorWorld[0] +
        explodeFactor * orderScale * part.explodeVector[0];
      const ay =
        part.callout.anchorWorld[1] +
        explodeFactor * orderScale * part.explodeVector[1];
      const az =
        part.callout.anchorWorld[2] +
        explodeFactor * orderScale * part.explodeVector[2];

      tempVec.current.set(ax, ay, az).project(camera);
      const x = (tempVec.current.x * 0.5 + 0.5) * size.width;
      const y = (-tempVec.current.y * 0.5 + 0.5) * size.height;
      if (x < minX) minX = x;
      if (x > maxX) maxX = x;

      const visible =
        x >= 8 && x <= size.width - 8 && y >= 8 && y <= size.height - 8;

      const rx = Math.round(x);
      const ry = Math.round(y);
      sig += `${part.partId}:${rx},${ry},${visible ? 1 : 0};`;

      pins.push({
        partId: part.partId,
        label: part.callout.label,
        x: rx,
        y: ry,
        visible,
      });
    }

    if (sig !== prevSigRef.current) {
      prevSigRef.current = sig;
      onUpdate({
        pins,
        modelBox: {
          minX: Number.isFinite(minX) ? Math.round(minX) : size.width * 0.25,
          maxX: Number.isFinite(maxX) ? Math.round(maxX) : size.width * 0.75,
          minY: Number.isFinite(minY) ? Math.round(minY) : size.height * 0.2,
          maxY: Number.isFinite(maxY) ? Math.round(maxY) : size.height * 0.8,
        },
        viewport: { width: size.width, height: size.height },
      });
    }
  });

  return null;
}

interface PositionedTag {
  pin: ProjectedPin;
  side: "left" | "right";
  edgeX: number;
  elbowX: number;
  tagY: number;
}

function layoutColumn(
  items: ProjectedPin[],
  side: "left" | "right",
  edgeX: number,
  elbowOffset: number,
  viewportHeight: number,
): PositionedTag[] {
  if (items.length === 0) return [];
  const sorted = [...items].sort((a, b) => a.y - b.y);
  const gap = 34;
  const maxY = Math.max(40, viewportHeight - 34);

  const placed: PositionedTag[] = sorted.map((pin) => ({
    pin,
    side,
    edgeX,
    elbowX: side === "left" ? edgeX + elbowOffset : edgeX - elbowOffset,
    tagY: Math.max(24, Math.min(maxY, pin.y)),
  }));

  for (let i = 1; i < placed.length; i++) {
    if (placed[i].tagY - placed[i - 1].tagY < gap) {
      placed[i].tagY = placed[i - 1].tagY + gap;
    }
  }
  if (placed[placed.length - 1].tagY > maxY) {
    placed[placed.length - 1].tagY = maxY;
    for (let i = placed.length - 2; i >= 0; i--) {
      if (placed[i + 1].tagY - placed[i].tagY < gap) {
        placed[i].tagY = Math.max(20, placed[i + 1].tagY - gap);
      }
    }
  }

  return placed;
}

interface CalloutOverlayProps {
  sceneState: ProjectedSceneState;
  selectedPartId: string | null;
  isolated: boolean;
  faultRoles: Map<string, FaultRole>;
  onSelectPart: (partId: string) => void;
}

export function CalloutOverlay({
  sceneState,
  selectedPartId,
  isolated,
  faultRoles,
  onSelectPart,
}: CalloutOverlayProps) {
  const { pins, modelBox, viewport } = sceneState;
  const visiblePins = pins.filter((p) => p.visible);
  if (visiblePins.length === 0 || viewport.width === 0) return null;

  const modelMidX = (modelBox.minX + modelBox.maxX) / 2;
  const leftPins: ProjectedPin[] = [];
  const rightPins: ProjectedPin[] = [];

  for (const p of visiblePins) {
    if (p.x <= modelMidX) {
      leftPins.push(p);
    } else {
      rightPins.push(p);
    }
  }

  // Balance columns if all anchors fall on one side of center
  if (leftPins.length === 0 && rightPins.length > 2) {
    rightPins.sort((a, b) => a.x - b.x);
    leftPins.push(...rightPins.splice(0, Math.floor(rightPins.length / 2)));
  } else if (rightPins.length === 0 && leftPins.length > 2) {
    leftPins.sort((a, b) => a.x - b.x);
    rightPins.push(...leftPins.splice(Math.ceil(leftPins.length / 2)));
  }

  const leftEdgeX = Math.max(195, Math.min(modelBox.minX - 24, viewport.width * 0.26));
  const rightEdgeX = Math.min(
    viewport.width - 195,
    Math.max(modelBox.maxX + 24, viewport.width * 0.74),
  );

  const positioned = [
    ...layoutColumn(leftPins, "left", leftEdgeX, 16, viewport.height),
    ...layoutColumn(rightPins, "right", rightEdgeX, 16, viewport.height),
  ];

  const hasFault = faultRoles.size > 0;

  return (
    <div className="callout-layer" data-testid="callout-layer">
      <svg className="callout-svg">
        {positioned.map(({ pin, edgeX, elbowX, tagY }) => {
          const isSelected = selectedPartId === pin.partId;
          const role = faultRoles.get(pin.partId);
          const isDimmed =
            (isolated && selectedPartId !== null && !isSelected) ||
            (hasFault && role === "unaffected");

          return (
            <g key={pin.partId} opacity={isDimmed ? 0.25 : 1}>
              <polyline
                points={`${pin.x},${pin.y} ${elbowX},${tagY} ${edgeX},${tagY}`}
                fill="none"
                stroke="#111111"
                strokeWidth={isSelected ? 2 : 1.5}
              />
              <circle
                cx={pin.x}
                cy={pin.y}
                r={4}
                fill={
                  hasFault && role && role !== "unaffected"
                    ? FAULT_COLORS[role]
                    : isSelected
                      ? "#FFE500"
                      : "#111111"
                }
                stroke="#111111"
                strokeWidth={1.5}
              />
            </g>
          );
        })}
      </svg>

      {positioned.map(({ pin, side, edgeX, tagY }) => {
        const isSelected = selectedPartId === pin.partId;
        const role = faultRoles.get(pin.partId);
        const isDimmed =
          (isolated && selectedPartId !== null && !isSelected) ||
          (hasFault && role === "unaffected");

        const bg =
          hasFault && role && role !== "unaffected"
            ? FAULT_COLORS[role]
            : isSelected
              ? "#FFE500"
              : "#FFFFFF";
        const fg = role === "origin" ? "#FFFFFF" : "#111111";

        return (
          <button
            key={pin.partId}
            type="button"
            data-testid={`callout-pin-${pin.partId}`}
            className={`callout-pill ${side === "left" ? "callout-left" : "callout-right"}`}
            style={{
              left: `${edgeX}px`,
              top: `${tagY}px`,
              backgroundColor: bg,
              color: fg,
              opacity: isDimmed ? 0.25 : 1,
            }}
            onClick={() => onSelectPart(pin.partId)}
          >
            {pin.label}
          </button>
        );
      })}
    </div>
  );
}
