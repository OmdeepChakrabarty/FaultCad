import { Document, NodeIO, type Accessor, type Material, type Mesh } from "@gltf-transform/core";
import {
  hexToLinearRgba,
  zUpEulerToYUpQuat,
  zUpToYUp,
  type BoundingBox,
  type IRPartSpec,
  type Vec3,
} from "@faultcad/ir";
import type { CompiledPartResult } from "@faultcad/kernel-adapter";

export interface PackedGlbOutput {
  glbBytes: Uint8Array;
  boundingBoxMm: BoundingBox;
}

const MM_PER_METER = 1000;

/**
 * Packs individual Sculta part GLBs into a single binary GLB using `@gltf-transform/core`.
 * - Converts Sculta's glTF meter coordinates back to millimeters (`1 unit = 1 mm`)
 *   so GLB vertices, manifest bounds, and viewer explode offsets share identical units.
 * - Sets each part node's name strictly equal to `spec.partId`.
 */
export async function packAssemblyGlb(
  parts: Array<{ spec: IRPartSpec; compiled: CompiledPartResult }>,
): Promise<PackedGlbOutput> {
  const io = new NodeIO();
  const outDoc = new Document();
  const outBuffer = outDoc.createBuffer("faultcad-buffer");
  const outScene = outDoc.createScene("faultcad-scene");

  const globalMin: Vec3 = [Infinity, Infinity, Infinity];
  const globalMax: Vec3 = [-Infinity, -Infinity, -Infinity];

  for (const { spec, compiled } of parts) {
    const srcDoc = await io.readBinary(compiled.glbBytes);
    const srcMeshes = srcDoc.getRoot().listMeshes();
    if (srcMeshes.length === 0) {
      throw new Error(`Compiled GLB for "${spec.partId}" contains no meshes.`);
    }

    const posYUp = zUpToYUp(spec.transform.position);
    const rotYUp = zUpEulerToYUpQuat(spec.transform.rotationDeg);

    const outMesh = cloneMeshInMillimeters(
      outDoc,
      outBuffer,
      srcMeshes[0],
      spec,
    );

    const outNode = outDoc
      .createNode(spec.partId)
      .setMesh(outMesh)
      .setTranslation(posYUp)
      .setRotation(rotYUp);

    outScene.addChild(outNode);

    // Accumulate transformed AABB across all position vertices.
    for (const prim of outMesh.listPrimitives()) {
      const posAttr = prim.getAttribute("POSITION");
      if (!posAttr) continue;
      const arr = posAttr.getArray();
      if (!(arr instanceof Float32Array)) continue;
      for (let i = 0; i < arr.length; i += 3) {
        const worldPt = applyTranslationAndQuat(
          [arr[i], arr[i + 1], arr[i + 2]],
          posYUp,
          rotYUp,
        );
        for (let k = 0; k < 3; k++) {
          if (worldPt[k] < globalMin[k]) globalMin[k] = worldPt[k];
          if (worldPt[k] > globalMax[k]) globalMax[k] = worldPt[k];
        }
      }
    }
  }

  const boundingBoxMm: BoundingBox = Number.isFinite(globalMin[0])
    ? { min: roundVec3(globalMin), max: roundVec3(globalMax) }
    : { min: [0, 0, 0], max: [0, 0, 0] };

  const glbBytes = await io.writeBinary(outDoc);
  return { glbBytes, boundingBoxMm };
}

function cloneMeshInMillimeters(
  outDoc: Document,
  outBuffer: ReturnType<Document["createBuffer"]>,
  srcMesh: Mesh,
  spec: IRPartSpec,
): Mesh {
  const outMesh = outDoc.createMesh(spec.partId);

  for (const srcPrim of srcMesh.listPrimitives()) {
    const outPrim = outDoc.createPrimitive().setMode(srcPrim.getMode());

    for (const semantic of srcPrim.listSemantics()) {
      const srcAcc = srcPrim.getAttribute(semantic);
      if (!srcAcc) continue;
      const cloned = cloneAccessor(outDoc, outBuffer, srcAcc, semantic === "POSITION");
      outPrim.setAttribute(semantic, cloned);
    }

    const srcIndices = srcPrim.getIndices();
    if (srcIndices) {
      outPrim.setIndices(cloneAccessor(outDoc, outBuffer, srcIndices, false));
    }

    const outMat = createPartMaterial(outDoc, srcPrim.getMaterial(), spec);
    outPrim.setMaterial(outMat);
    outMesh.addPrimitive(outPrim);
  }

  return outMesh;
}

function cloneAccessor(
  outDoc: Document,
  outBuffer: ReturnType<Document["createBuffer"]>,
  srcAcc: Accessor,
  scaleToMillimeters: boolean,
): Accessor {
  const srcArray = srcAcc.getArray();
  if (!srcArray) {
    throw new Error("Unexpected empty glTF accessor array.");
  }
  const copy = srcArray.slice();
  if (scaleToMillimeters && copy instanceof Float32Array) {
    for (let i = 0; i < copy.length; i++) {
      copy[i] *= MM_PER_METER;
    }
  }
  return outDoc
    .createAccessor()
    .setType(srcAcc.getType())
    .setNormalized(srcAcc.getNormalized())
    .setArray(copy)
    .setBuffer(outBuffer);
}

function createPartMaterial(
  outDoc: Document,
  srcMat: Material | null,
  spec: IRPartSpec,
): Material {
  const outMat = outDoc.createMaterial(`${spec.partId}-mat`);
  if (spec.colorHex) {
    outMat.setBaseColorFactor(hexToLinearRgba(spec.colorHex));
  } else if (srcMat) {
    outMat.setBaseColorFactor(srcMat.getBaseColorFactor());
  }
  outMat.setMetallicFactor(0.1);
  outMat.setRoughnessFactor(0.7);
  return outMat;
}

function applyTranslationAndQuat(
  v: Vec3,
  t: Vec3,
  q: [number, number, number, number],
): Vec3 {
  const [vx, vy, vz] = v;
  const [qx, qy, qz, qw] = q;
  // q * v * q^-1
  const ix = qw * vx + qy * vz - qz * vy;
  const iy = qw * vy + qz * vx - qx * vz;
  const iz = qw * vz + qx * vy - qy * vx;
  const iw = -qx * vx - qy * vy - qz * vz;

  return [
    ix * qw + iw * -qx + iy * -qz - iz * -qy + t[0],
    iy * qw + iw * -qy + iz * -qx - ix * -qz + t[1],
    iz * qw + iw * -qz + ix * -qy - iy * -qx + t[2],
  ];
}

function roundVec3(v: Vec3): Vec3 {
  return [
    Math.round(v[0] * 1000) / 1000,
    Math.round(v[1] * 1000) / 1000,
    Math.round(v[2] * 1000) / 1000,
  ];
}
