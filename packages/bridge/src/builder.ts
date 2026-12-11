import { createHash } from "node:crypto";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import {
  AssemblyManifestSchema,
  FaultCADIRSchema,
  transformLocalZUpToWorldYUp,
  zUpToYUp,
  type AssemblyManifest,
  type BoundingBox,
  type FaultCADIR,
  type IRPartSpec,
} from "@faultcad/ir";
import {
  ScultaAdapter,
  checkAssemblyClearance,
  type CompiledPartResult,
} from "@faultcad/kernel-adapter";
import { packAssemblyGlb } from "./glb-packer.js";

export interface BuildOptions {
  partFilter?: string[];
}

export interface ExportOptions extends BuildOptions {
  outDir?: string;
}

export interface BuildResult {
  machineId: string;
  irHash: string;
  parts: Array<{
    partId: string;
    watertight: boolean;
    tris: number;
    sizeMm: [number, number, number];
    minWallMm: number | null;
    elapsedMs: number;
  }>;
}

export interface ExportResult extends BuildResult {
  outDir: string;
  glbPath: string;
  manifestPath: string;
  glbBytes: number;
  boundingBox: BoundingBox;
}

export async function loadMachineIR(
  projectDir: string,
): Promise<{ ir: FaultCADIR; rawIr: string }> {
  const irPath = path.join(projectDir, "machine.ir.json");
  const rawIr = await readFile(irPath, "utf8");
  const ir = FaultCADIRSchema.parse(JSON.parse(rawIr));
  return { ir, rawIr };
}

async function compileParts(
  projectDir: string,
  ir: FaultCADIR,
  rawIr: string,
  partFilter?: string[],
): Promise<{
  irHash: string;
  compiledParts: Array<{ spec: IRPartSpec; compiled: CompiledPartResult }>;
}> {
  const adapter = new ScultaAdapter();
  const hash = createHash("sha256").update(rawIr);

  const selectedSpecs = partFilter?.length
    ? ir.parts.filter((p) => partFilter.includes(p.partId))
    : ir.parts;

  if (selectedSpecs.length === 0) {
    throw new Error("No matching parts found for compilation.");
  }

  const compiledParts: Array<{ spec: IRPartSpec; compiled: CompiledPartResult }> = [];
  for (const spec of selectedSpecs) {
    const srcPath = path.resolve(projectDir, spec.sourceFile);
    const sourceCode = await readFile(srcPath, "utf8");
    hash.update(spec.partId).update(sourceCode);
    const compiled = await adapter.compilePart({ spec, sourceCode });
    compiledParts.push({ spec, compiled });
  }

  return {
    irHash: hash.digest("hex").slice(0, 12),
    compiledParts,
  };
}

export async function buildMachine(
  projectDir: string,
  opts: BuildOptions = {},
): Promise<BuildResult> {
  const absDir = path.resolve(projectDir);
  const { ir, rawIr } = await loadMachineIR(absDir);
  const { irHash, compiledParts } = await compileParts(
    absDir,
    ir,
    rawIr,
    opts.partFilter,
  );

  return {
    machineId: ir.machineId,
    irHash,
    parts: compiledParts.map(({ compiled }) => ({
      partId: compiled.partId,
      watertight: compiled.invariants.watertight,
      tris: compiled.invariants.tris,
      sizeMm: compiled.invariants.sizeMm,
      minWallMm: compiled.invariants.minWallMm,
      elapsedMs: compiled.elapsedMs,
    })),
  };
}

export function createManifestDocument(
  ir: FaultCADIR,
  boundingBox: BoundingBox,
  irHash: string,
  watertight: boolean,
  clearanceSummary?: {
    passed: boolean;
    minClearanceMm: number;
    maxPenetrationMm: number;
  },
): AssemblyManifest {
  const manifest: AssemblyManifest = {
    schemaVersion: "1.0.0",
    machineId: ir.machineId,
    title: ir.title,
    units: ir.units,
    boundingBox,
    parts: ir.parts.map((part) => ({
      partId: part.partId,
      nodeName: part.partId,
      parentId: null,
      subsystem: part.subsystem,
      ...(part.colorHex ? { colorHex: part.colorHex } : {}),
      explodeVector: zUpToYUp(part.explodeVector),
      explodeOrder: part.explodeOrder,
      ...(part.cutawayGroup ? { cutawayGroup: part.cutawayGroup } : {}),
      callout: {
        label: part.callout.label,
        summary: part.callout.summary,
        ...(part.callout.nominalSpec
          ? { nominalSpec: part.callout.nominalSpec }
          : {}),
        anchorWorld: transformLocalZUpToWorldYUp(
          part.callout.anchorLocal,
          part.transform.position,
          part.transform.rotationDeg,
        ),
      },
    })),
    faultGraph: {
      edges: ir.faultGraph,
    },
    verificationReceipt: {
      engine: clearanceSummary ? "sculta+bvh" : "sculta-strict",
      watertight,
      minClearanceMm: clearanceSummary?.minClearanceMm ?? 0,
      maxPenetrationMm: clearanceSummary?.maxPenetrationMm ?? 0,
      passed: watertight && (clearanceSummary ? clearanceSummary.passed : true),
      irHash,
      verifiedAt: new Date().toISOString(),
    },
  };

  return AssemblyManifestSchema.parse(manifest);
}

export async function manifestMachine(
  projectDir: string,
  opts: ExportOptions = {},
): Promise<{ manifestPath: string; manifest: AssemblyManifest }> {
  const absDir = path.resolve(projectDir);
  const outDir = path.resolve(absDir, opts.outDir ?? "dist");
  const { ir, rawIr } = await loadMachineIR(absDir);
  const { irHash, compiledParts } = await compileParts(absDir, ir, rawIr);
  const { boundingBoxMm } = await packAssemblyGlb(compiledParts);
  const clearance = await checkAssemblyClearance(compiledParts, ir.mates);

  const watertight = compiledParts.every((p) => p.compiled.invariants.watertight);
  const manifest = createManifestDocument(
    ir,
    boundingBoxMm,
    irHash,
    watertight,
    clearance,
  );

  await mkdir(outDir, { recursive: true });
  const manifestPath = path.join(outDir, "manifest.json");
  await writeFile(manifestPath, JSON.stringify(manifest, null, 2) + "\n", "utf8");
  return { manifestPath, manifest };
}

export async function exportMachine(
  projectDir: string,
  opts: ExportOptions = {},
): Promise<ExportResult> {
  const absDir = path.resolve(projectDir);
  const outDir = path.resolve(absDir, opts.outDir ?? "dist");
  const { ir, rawIr } = await loadMachineIR(absDir);
  const { irHash, compiledParts } = await compileParts(
    absDir,
    ir,
    rawIr,
    opts.partFilter,
  );
  const { glbBytes, boundingBoxMm } = await packAssemblyGlb(compiledParts);
  const clearance = opts.partFilter?.length
    ? undefined
    : await checkAssemblyClearance(compiledParts, ir.mates);

  const watertight = compiledParts.every((p) => p.compiled.invariants.watertight);
  const manifest = createManifestDocument(
    ir,
    boundingBoxMm,
    irHash,
    watertight,
    clearance,
  );

  await mkdir(outDir, { recursive: true });
  const glbPath = path.join(outDir, "model.glb");
  const manifestPath = path.join(outDir, "manifest.json");

  await Promise.all([
    writeFile(glbPath, glbBytes),
    writeFile(manifestPath, JSON.stringify(manifest, null, 2) + "\n", "utf8"),
  ]);

  return {
    machineId: ir.machineId,
    irHash,
    parts: compiledParts.map(({ compiled }) => ({
      partId: compiled.partId,
      watertight: compiled.invariants.watertight,
      tris: compiled.invariants.tris,
      sizeMm: compiled.invariants.sizeMm,
      minWallMm: compiled.invariants.minWallMm,
      elapsedMs: compiled.elapsedMs,
    })),
    outDir,
    glbPath,
    manifestPath,
    glbBytes: glbBytes.byteLength,
    boundingBox: boundingBoxMm,
  };
}
