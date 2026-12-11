import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { FaultCADIRSchema, type FaultCADIR, type IRPartSpec } from "@faultcad/ir";
import {
  ScultaAdapter,
  checkAssemblyClearance,
  type CompiledPartResult,
} from "@faultcad/kernel-adapter";

export type GateCheckName =
  | "MANIFOLD"
  | "BOUNDS"
  | "WALL_THICKNESS"
  | "CLEARANCE"
  | "DAG_INTEGRITY";

export interface GateFailureItem {
  code: string;
  partIds: string[];
  measuredMm?: number;
  expectedMm?: string;
  overlapAxis?: "x" | "y" | "z";
  suggestedFix: string;
}

export interface VerifyReport {
  status: "PASS" | "FAIL";
  irHash: string;
  passedChecks: GateCheckName[];
  failures: GateFailureItem[];
  summary: {
    minClearanceMm: number;
    maxPenetrationMm: number;
  };
  retryBudgetRemaining: number;
}

export interface VerifyOptions {
  retriesUsed?: number;
  maxRetries?: number;
}

const DEFAULT_MIN_WALL_MM = 0.8;
const BOUNDS_TOLERANCE_RATIO = 0.15;
const MAX_FAILURES_IN_PAYLOAD = 3;

function checkDagIntegrity(ir: FaultCADIR): GateFailureItem[] {
  const partIds = new Set(ir.parts.map((p) => p.partId));
  const failures: GateFailureItem[] = [];

  for (const mate of ir.mates) {
    if (!partIds.has(mate.partA) || !partIds.has(mate.partB)) {
      failures.push({
        code: "DAG_INVALID_MATE_REF",
        partIds: [mate.partA, mate.partB],
        suggestedFix: "Ensure mate partA and partB reference declared partIds.",
      });
    }
  }

  const adj = new Map<string, string[]>();
  const inDegree = new Map<string, number>();
  for (const id of partIds) {
    adj.set(id, []);
    inDegree.set(id, 0);
  }

  for (const edge of ir.faultGraph) {
    if (!partIds.has(edge.fromPartId) || !partIds.has(edge.toPartId)) {
      failures.push({
        code: "DAG_INVALID_EDGE_REF",
        partIds: [edge.fromPartId, edge.toPartId],
        suggestedFix: "Ensure faultGraph edges reference declared partIds.",
      });
      continue;
    }
    if (edge.fromPartId === edge.toPartId) {
      failures.push({
        code: "DAG_SELF_LOOP",
        partIds: [edge.fromPartId],
        suggestedFix: `Remove self-loop edge on ${edge.fromPartId}.`,
      });
      continue;
    }
    adj.get(edge.fromPartId)!.push(edge.toPartId);
    inDegree.set(edge.toPartId, (inDegree.get(edge.toPartId) ?? 0) + 1);
  }

  // Kahn topological sort to detect cycles in faultGraph.
  const queue: string[] = [];
  for (const [id, deg] of inDegree.entries()) {
    if (deg === 0) queue.push(id);
  }
  let visited = 0;
  while (queue.length > 0) {
    const curr = queue.shift()!;
    visited++;
    for (const next of adj.get(curr) ?? []) {
      const nextDeg = (inDegree.get(next) ?? 1) - 1;
      inDegree.set(next, nextDeg);
      if (nextDeg === 0) queue.push(next);
    }
  }

  if (visited < partIds.size) {
    const cyclicParts = [...inDegree.entries()]
      .filter(([, deg]) => deg > 0)
      .map(([id]) => id);
    failures.push({
      code: "DAG_CYCLE_DETECTED",
      partIds: cyclicParts.slice(0, 3),
      suggestedFix: "Break cycle in faultGraph so fault propagation is a DAG.",
    });
  }

  return failures;
}

function checkBoundsAndWalls(
  compiledParts: Array<{ spec: IRPartSpec; compiled: CompiledPartResult }>,
): {
  boundsFailures: GateFailureItem[];
  wallFailures: GateFailureItem[];
  boundsChecked: boolean;
} {
  const boundsFailures: GateFailureItem[] = [];
  const wallFailures: GateFailureItem[] = [];
  let boundsChecked = false;

  for (const { spec, compiled } of compiledParts) {
    if (spec.expectedBoundsMm) {
      boundsChecked = true;
      const actual = compiled.invariants.sizeMm;
      const expected = spec.expectedBoundsMm;
      const axes: Array<"x" | "y" | "z"> = ["x", "y", "z"];
      for (let k = 0; k < 3; k++) {
        const denom = Math.max(expected[k], 1);
        const relErr = Math.abs(actual[k] - expected[k]) / denom;
        if (relErr > BOUNDS_TOLERANCE_RATIO) {
          boundsFailures.push({
            code: "BOUNDS_MISMATCH",
            partIds: [spec.partId],
            measuredMm: Math.round(actual[k] * 100) / 100,
            expectedMm: `${expected[k].toFixed(1)}+-15%`,
            overlapAxis: axes[k],
            suggestedFix: `Adjust ${spec.partId} ${axes[k]}-extent or update expectedBoundsMm.`,
          });
          break;
        }
      }
    }

    const minReq = spec.minWallMm ?? DEFAULT_MIN_WALL_MM;
    const minWall = compiled.invariants.minWallMm;
    if (minWall !== null && minWall < minReq - 0.02) {
      wallFailures.push({
        code: "WALL_THICKNESS_VIOLATION",
        partIds: [spec.partId],
        measuredMm: Math.round(minWall * 100) / 100,
        expectedMm: `>= ${minReq.toFixed(2)}`,
        suggestedFix: `Thicken thin walls in ${spec.sourceFile} to >= ${minReq} mm.`,
      });
    }
  }

  return { boundsFailures, wallFailures, boundsChecked };
}

export async function verifyMachine(
  projectDir: string,
  opts: VerifyOptions = {},
): Promise<VerifyReport> {
  const absDir = path.resolve(projectDir);
  const rawIr = await readFile(path.join(absDir, "machine.ir.json"), "utf8");
  const ir = FaultCADIRSchema.parse(JSON.parse(rawIr));

  const maxRetries = opts.maxRetries ?? 3;
  const retriesUsed = opts.retriesUsed ?? 0;

  const adapter = new ScultaAdapter();
  const hash = createHash("sha256").update(rawIr);
  const compiledParts: Array<{ spec: IRPartSpec; compiled: CompiledPartResult }> = [];
  const manifoldFailures: GateFailureItem[] = [];

  for (const spec of ir.parts) {
    const srcPath = path.resolve(absDir, spec.sourceFile);
    const sourceCode = await readFile(srcPath, "utf8");
    hash.update(spec.partId).update(sourceCode);
    try {
      const compiled = await adapter.compilePart({ spec, sourceCode });
      compiledParts.push({ spec, compiled });
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err);
      manifoldFailures.push({
        code: "MANIFOLD_COMPILE_ERROR",
        partIds: [spec.partId],
        suggestedFix: msg.slice(0, 120),
      });
    }
  }

  const irHash = hash.digest("hex").slice(0, 12);
  const passedChecks: GateCheckName[] = [];
  const allFailures: GateFailureItem[] = [];

  if (manifoldFailures.length === 0) {
    passedChecks.push("MANIFOLD");
  } else {
    allFailures.push(...manifoldFailures);
  }

  const dagFailures = checkDagIntegrity(ir);
  if (dagFailures.length === 0) {
    passedChecks.push("DAG_INTEGRITY");
  } else {
    allFailures.push(...dagFailures);
  }

  let minClearanceMm = 0;
  let maxPenetrationMm = 0;

  if (manifoldFailures.length === 0) {
    const { boundsFailures, wallFailures } = checkBoundsAndWalls(compiledParts);
    if (boundsFailures.length === 0) {
      passedChecks.push("BOUNDS");
    } else {
      allFailures.push(...boundsFailures);
    }

    if (wallFailures.length === 0) {
      passedChecks.push("WALL_THICKNESS");
    } else {
      allFailures.push(...wallFailures);
    }

    const clearance = await checkAssemblyClearance(compiledParts, ir.mates);
    minClearanceMm = clearance.minClearanceMm;
    maxPenetrationMm = clearance.maxPenetrationMm;

    if (clearance.passed) {
      passedChecks.push("CLEARANCE");
    } else {
      for (const f of clearance.findings) {
        allFailures.push({
          code: f.code,
          partIds: f.partIds,
          measuredMm: f.measuredMm,
          expectedMm: f.expectedMm,
          overlapAxis: f.overlapAxis,
          suggestedFix: f.suggestedFix,
        });
      }
    }
  }

  const passed = allFailures.length === 0;
  const retryBudgetRemaining = passed
    ? Math.max(0, maxRetries - retriesUsed)
    : Math.max(0, maxRetries - retriesUsed - 1);

  return {
    status: passed ? "PASS" : "FAIL",
    irHash,
    passedChecks,
    failures: allFailures.slice(0, MAX_FAILURES_IN_PAYLOAD),
    summary: {
      minClearanceMm,
      maxPenetrationMm,
    },
    retryBudgetRemaining,
  };
}
