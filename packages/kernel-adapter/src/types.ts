import type { IRPartSpec, Vec3 } from "@faultcad/ir";

export interface PartInvariantsSummary {
  watertight: boolean;
  nonManifoldEdges: number;
  boundaryEdges: number;
  degenerateFaces: number;
  nanVerts: number;
  verts: number;
  faces: number;
  tris: number;
  volumeMm3: number;
  bboxMinMm: Vec3;
  bboxMaxMm: Vec3;
  sizeMm: Vec3;
  minWallMm: number | null;
}

export interface CompiledPartResult {
  partId: string;
  scultaPartName: string;
  glbBytes: Uint8Array;
  invariants: PartInvariantsSummary;
  elapsedMs: number;
  warnings: string[];
}

export interface CompilePartInput {
  spec: IRPartSpec;
  sourceCode: string;
}

export interface GeometryKernel {
  readonly name: string;
  compilePart(input: CompilePartInput): Promise<CompiledPartResult>;
}
