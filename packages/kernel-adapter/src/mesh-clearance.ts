import { NodeIO } from "@gltf-transform/core";
import {
  yUpToZUp,
  zUpEulerToYUpQuat,
  zUpToYUp,
  type IRMateConstraint,
  type IRPartSpec,
  type Vec3,
} from "@faultcad/ir";
import * as THREE from "three";
import { MeshBVH, type HitPointInfo } from "three-mesh-bvh";
import type { CompiledPartResult } from "./types.js";

const MM_PER_METER = 1000;
const IDENTITY_MATRIX = new THREE.Matrix4();
const COPLANAR_NORMAL_DOT = 0.9995;
const COPLANAR_DIST_TOL = 1e-3;

export type AxisName = "x" | "y" | "z";

export interface ClearanceFinding {
  code: "COLLISION_INTERFERENCE" | "MATE_CLEARANCE_VIOLATION";
  partIds: [string, string];
  measuredMm: number;
  expectedMm: string;
  overlapAxis: AxisName;
  suggestedFix: string;
}

export interface ClearanceReport {
  passed: boolean;
  minClearanceMm: number;
  maxPenetrationMm: number;
  findings: ClearanceFinding[];
}

interface PreparedPartMesh {
  spec: IRPartSpec;
  geometry: THREE.BufferGeometry;
  bvh: MeshBVH;
  worldBox: THREE.Box3;
  centerYUp: THREE.Vector3;
}

/**
 * Converts a compiled Sculta part GLB into a world-transformed Y-up millimeter
 * THREE.BufferGeometry + MeshBVH matching `glb-packer.ts` (`[x, z, -y]`, 1 unit = 1 mm).
 */
async function preparePartMesh(
  io: NodeIO,
  spec: IRPartSpec,
  compiled: CompiledPartResult,
): Promise<PreparedPartMesh> {
  const doc = await io.readBinary(compiled.glbBytes);
  const srcMeshes = doc.getRoot().listMeshes();
  if (srcMeshes.length === 0) {
    throw new Error(`Compiled GLB for "${spec.partId}" contains no meshes.`);
  }

  const positions: number[] = [];
  const indices: number[] = [];
  let vertexOffset = 0;

  for (const prim of srcMeshes[0].listPrimitives()) {
    const posAcc = prim.getAttribute("POSITION");
    if (!posAcc) continue;
    const posArr = posAcc.getArray();
    if (!posArr) continue;

    for (let i = 0; i < posArr.length; i++) {
      positions.push(Number(posArr[i]) * MM_PER_METER);
    }

    const idxAcc = prim.getIndices();
    const vertCount = posArr.length / 3;
    if (idxAcc) {
      const idxArr = idxAcc.getArray();
      if (idxArr) {
        for (let i = 0; i < idxArr.length; i++) {
          indices.push(Number(idxArr[i]) + vertexOffset);
        }
      }
    } else {
      for (let i = 0; i < vertCount; i++) {
        indices.push(vertexOffset + i);
      }
    }
    vertexOffset += vertCount;
  }

  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  geometry.setIndex(indices);

  const posYUp = zUpToYUp(spec.transform.position);
  const rotYUp = zUpEulerToYUpQuat(spec.transform.rotationDeg);
  const worldMat = new THREE.Matrix4().compose(
    new THREE.Vector3(posYUp[0], posYUp[1], posYUp[2]),
    new THREE.Quaternion(rotYUp[0], rotYUp[1], rotYUp[2], rotYUp[3]),
    new THREE.Vector3(1, 1, 1),
  );
  geometry.applyMatrix4(worldMat);
  geometry.computeBoundingBox();

  const worldBox = geometry.boundingBox!.clone();
  const centerYUp = new THREE.Vector3();
  worldBox.getCenter(centerYUp);
  const bvh = new MeshBVH(geometry);

  return { spec, geometry, bvh, worldBox, centerYUp };
}

function findMate(
  mates: IRMateConstraint[],
  a: string,
  b: string,
): IRMateConstraint | undefined {
  return mates.find(
    (m) => (m.partA === a && m.partB === b) || (m.partA === b && m.partB === a),
  );
}

/**
 * Checks if `inner` has a vertex strictly inside solid `outer` via odd-even ray parity.
 * Distinguishes hollow-cavity nesting (even hits = outside solid) from true solid engulfing.
 */
function isSolidContained(outer: PreparedPartMesh, inner: PreparedPartMesh): boolean {
  const posAttr = inner.geometry.getAttribute("position");
  if (!posAttr || posAttr.count === 0) return false;

  const sample = new THREE.Vector3(posAttr.getX(0), posAttr.getY(0), posAttr.getZ(0));
  const ray = new THREE.Ray(sample, new THREE.Vector3(1, 0.00137, 0.00291).normalize());
  const hits = outer.bvh.raycast(ray, THREE.DoubleSide);
  hits.sort((a, b) => a.distance - b.distance);

  let uniqueHits = 0;
  let lastDist = -1;
  for (const h of hits) {
    if (h.distance - lastDist > 1e-3) {
      uniqueHits++;
      lastDist = h.distance;
    }
  }
  return uniqueHits % 2 === 1;
}

interface OverlapAnalysis {
  penetrationMm: number;
  separationYUp: Vec3;
}

function analyzeTriangleOverlap(
  a: PreparedPartMesh,
  b: PreparedPartMesh,
): OverlapAnalysis | null {
  const interBox = new THREE.Box3();
  const seg = new THREE.Line3();
  const n1 = new THREE.Vector3();
  const n2 = new THREE.Vector3();
  const diff = new THREE.Vector3();
  let hasVolumetricCrossing = false;

  a.bvh.bvhcast(b.bvh, IDENTITY_MATRIX, {
    intersectsTriangles(tri1, tri2) {
      tri1.getNormal(n1);
      tri2.getNormal(n2);
      diff.subVectors(tri2.a, tri1.a);
      const isCoplanar =
        Math.abs(n1.dot(n2)) > COPLANAR_NORMAL_DOT &&
        Math.abs(n1.dot(diff)) < COPLANAR_DIST_TOL;

      if (isCoplanar) {
        // Flush face contact with coplanar triangles is not volumetric penetration;
        // skipping before intersectsTriangle also avoids three-mesh-bvh coplanar console spam.
        return false;
      }

      if (!tri1.intersectsTriangle(tri2, seg)) {
        return false;
      }

      hasVolumetricCrossing = true;
      interBox.expandByPoint(seg.start);
      interBox.expandByPoint(seg.end);
      return false;
    },
  });

  if (!hasVolumetricCrossing) {
    // Check full containment (e.g. one solid completely inside another solid without crossing faces).
    const boxOverlap = a.worldBox.clone().intersect(b.worldBox);
    if (boxOverlap.isEmpty()) return null;

    const aContainsB = a.worldBox.containsBox(b.worldBox) && isSolidContained(a, b);
    const bContainsA = b.worldBox.containsBox(a.worldBox) && isSolidContained(b, a);
    if (!aContainsB && !bContainsA) {
      return null;
    }

    const size = new THREE.Vector3();
    boxOverlap.getSize(size);
    return pickMinimumSeparation(size, a.centerYUp, b.centerYUp);
  }

  const size = new THREE.Vector3();
  interBox.getSize(size);
  const boxOverlap = a.worldBox.clone().intersect(b.worldBox);
  if (boxOverlap.isEmpty()) return null;

  const boxSize = new THREE.Vector3();
  boxOverlap.getSize(boxSize);

  // If triangle intersections lie on a single entry plane (smaller part entering larger solid),
  // fall back to the AABB overlap depth along that degenerate axis.
  const effectiveSize = new THREE.Vector3(
    size.x >= 0.01 ? Math.min(size.x, boxSize.x) : boxSize.x,
    size.y >= 0.01 ? Math.min(size.y, boxSize.y) : boxSize.y,
    size.z >= 0.01 ? Math.min(size.z, boxSize.z) : boxSize.z,
  );

  if (Math.max(effectiveSize.x, effectiveSize.y, effectiveSize.z) < 0.01) {
    return null;
  }

  return pickMinimumSeparation(effectiveSize, a.centerYUp, b.centerYUp);
}

function pickMinimumSeparation(
  overlapSizeYUp: THREE.Vector3,
  centerA: THREE.Vector3,
  centerB: THREE.Vector3,
): OverlapAnalysis {
  const dims: [number, number, number] = [
    overlapSizeYUp.x,
    overlapSizeYUp.y,
    overlapSizeYUp.z,
  ];
  const centersA: [number, number, number] = [centerA.x, centerA.y, centerA.z];
  const centersB: [number, number, number] = [centerB.x, centerB.y, centerB.z];

  let bestAxis = 0;
  let bestDepth = Infinity;
  for (let k = 0; k < 3; k++) {
    if (dims[k] > 1e-4 && dims[k] < bestDepth) {
      bestDepth = dims[k];
      bestAxis = k;
    }
  }

  if (!Number.isFinite(bestDepth)) {
    bestDepth = Math.max(dims[0], dims[1], dims[2]);
    bestAxis = dims.indexOf(bestDepth);
  }

  const dirYUp = centersB[bestAxis] >= centersA[bestAxis] ? 1 : -1;
  const sepYUp: Vec3 = [0, 0, 0];
  sepYUp[bestAxis] = dirYUp * bestDepth;

  return {
    penetrationMm: round2(bestDepth),
    separationYUp: sepYUp,
  };
}

function formatAxisDeltaFix(
  partB: string,
  separationYUp: Vec3,
  extraGapMm: number,
): { overlapAxis: AxisName; suggestedFix: string } {
  // Map Y-up separation delta back to machine.ir.json Z-up transform.position via yUpToZUp.
  const sepIR = yUpToZUp(separationYUp);
  const abs = [Math.abs(sepIR[0]), Math.abs(sepIR[1]), Math.abs(sepIR[2])];
  const idx = abs[0] >= abs[1] && abs[0] >= abs[2] ? 0 : abs[1] >= abs[2] ? 1 : 2;
  const axes: AxisName[] = ["x", "y", "z"];
  const sign = sepIR[idx] >= 0 ? 1 : -1;
  const delta = round2(sepIR[idx] + sign * extraGapMm);
  const signed = `${delta >= 0 ? "+" : ""}${delta.toFixed(2)}`;

  return {
    overlapAxis: axes[idx],
    suggestedFix: `Shift ${partB} transform.position[${idx}] by ${signed} mm`,
  };
}

function round2(n: number): number {
  return Math.round(n * 100) / 100;
}

/**
 * Runs deterministic BVH clearance & collision checks across all assembly parts
 * using `three-mesh-bvh` in the Y-up millimeter coordinate frame.
 */
export async function checkAssemblyClearance(
  parts: Array<{ spec: IRPartSpec; compiled: CompiledPartResult }>,
  mates: IRMateConstraint[],
): Promise<ClearanceReport> {
  const io = new NodeIO();
  const prepared: PreparedPartMesh[] = [];
  for (const item of parts) {
    prepared.push(await preparePartMesh(io, item.spec, item.compiled));
  }

  const findings: ClearanceFinding[] = [];
  let minClearanceMm = Infinity;
  let maxPenetrationMm = 0;

  const hit1: HitPointInfo = { point: new THREE.Vector3(), distance: 0, faceIndex: 0 };
  const hit2: HitPointInfo = { point: new THREE.Vector3(), distance: 0, faceIndex: 0 };

  for (let i = 0; i < prepared.length; i++) {
    for (let j = i + 1; j < prepared.length; j++) {
      const a = prepared[i];
      const b = prepared[j];
      const mate = findMate(mates, a.spec.partId, b.spec.partId);

      // Broad-phase AABB intersection check
      if (a.worldBox.intersectsBox(b.worldBox)) {
        const overlap = analyzeTriangleOverlap(a, b);
        if (overlap && overlap.penetrationMm > 0.05) {
          maxPenetrationMm = Math.max(maxPenetrationMm, overlap.penetrationMm);
          minClearanceMm = Math.min(minClearanceMm, -overlap.penetrationMm);

          const allowedOverlap = mate ? mate.maxOverlapMm : 0;
          if (overlap.penetrationMm > allowedOverlap + 0.05) {
            const requiredGap = mate && mate.minGapMm > 0 ? mate.minGapMm : 0;
            const { overlapAxis, suggestedFix } = formatAxisDeltaFix(
              b.spec.partId,
              overlap.separationYUp,
              requiredGap,
            );
            findings.push({
              code: mate ? "MATE_CLEARANCE_VIOLATION" : "COLLISION_INTERFERENCE",
              partIds: [a.spec.partId, b.spec.partId],
              measuredMm: round2(-overlap.penetrationMm),
              expectedMm: mate ? `>= -${mate.maxOverlapMm.toFixed(2)}` : ">= 0.00",
              overlapAxis,
              suggestedFix,
            });
          }
          continue;
        }
      }

      // Narrow-phase closest surface distance when non-intersecting
      const distHit = a.bvh.closestPointToGeometry(
        b.geometry,
        IDENTITY_MATRIX,
        hit1,
        hit2,
      );
      const minDist = distHit ? round2(distHit.distance) : Infinity;
      if (Number.isFinite(minDist)) {
        minClearanceMm = Math.min(minClearanceMm, minDist);
      }

      if (mate && mate.minGapMm > 0 && minDist < mate.minGapMm - 0.02) {
        const deltaVecYUp: Vec3 = [
          hit2.point.x - hit1.point.x,
          hit2.point.y - hit1.point.y,
          hit2.point.z - hit1.point.z,
        ];
        const norm = Math.hypot(deltaVecYUp[0], deltaVecYUp[1], deltaVecYUp[2]);
        const dirYUp: Vec3 =
          norm > 1e-4
            ? [deltaVecYUp[0] / norm, deltaVecYUp[1] / norm, deltaVecYUp[2] / norm]
            : [0, 0, 1];
        const needed = mate.minGapMm - minDist;
        const { overlapAxis, suggestedFix } = formatAxisDeltaFix(
          b.spec.partId,
          [dirYUp[0] * needed, dirYUp[1] * needed, dirYUp[2] * needed],
          0,
        );
        findings.push({
          code: "MATE_CLEARANCE_VIOLATION",
          partIds: [a.spec.partId, b.spec.partId],
          measuredMm: minDist,
          expectedMm: `>= ${mate.minGapMm.toFixed(2)}`,
          overlapAxis,
          suggestedFix,
        });
      }
    }
  }

  return {
    passed: findings.length === 0,
    minClearanceMm: Number.isFinite(minClearanceMm) ? round2(minClearanceMm) : 0,
    maxPenetrationMm: round2(maxPenetrationMm),
    findings,
  };
}
