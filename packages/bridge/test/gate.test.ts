import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { mkdtemp, mkdir, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { verifyMachine } from "../src/index.js";

async function createTempMachine(
  irObj: Record<string, unknown>,
  parts: Record<string, string>,
): Promise<string> {
  const dir = await mkdtemp(path.join(os.tmpdir(), "faultcad-gate-"));
  await mkdir(path.join(dir, "parts"), { recursive: true });
  await writeFile(
    path.join(dir, "machine.ir.json"),
    JSON.stringify(irObj, null, 2),
    "utf8",
  );
  for (const [relPath, code] of Object.entries(parts)) {
    await writeFile(path.join(dir, relPath), code, "utf8");
  }
  return dir;
}

describe("@faultcad/bridge deterministic audit gate", () => {
  it("fails on intentional collision with exact overlapAxis & delta, then passes when fixed", async () => {
    const baseIr = {
      schemaVersion: "1.0.0",
      machineId: "collision-fixture",
      title: "Collision Fixture",
      units: "mm",
      kernel: "sculta",
      parts: [
        {
          partId: "block-a",
          subsystem: "base",
          sourceFile: "parts/block-a.sculta",
          transform: { position: [0, 0, 0], rotationDeg: [0, 0, 0] },
          explodeVector: [0, 0, 0],
          explodeOrder: 0,
          callout: { label: "Block A", summary: "Base block", anchorLocal: [0, 0, 0] },
        },
        {
          partId: "block-b",
          subsystem: "flange",
          sourceFile: "parts/block-b.sculta",
          // block-a is y in [-10, +10]; block-b is y in [-10, +10].
          // Shifting block-b by y=+17.5 puts it at y in [+7.5, +27.5] -> 2.5 mm overlap on IR y-axis!
          transform: { position: [0, 17.5, 0], rotationDeg: [0, 0, 0] },
          explodeVector: [0, 20, 0],
          explodeOrder: 1,
          callout: { label: "Block B", summary: "Mating flange", anchorLocal: [0, 0, 0] },
        },
      ],
      mates: [],
      faultGraph: [
        {
          fromPartId: "block-a",
          toPartId: "block-b",
          faultMode: "misalignment",
          severity: "warning",
          symptom: "Flange binding",
        },
      ],
    };

    const dir = await createTempMachine(baseIr, {
      "parts/block-a.sculta": "units(\"mm\")\npart = box(40, 20, 40)",
      "parts/block-b.sculta": "units(\"mm\")\npart = box(30, 20, 30)",
    });

    try {
      const failReport = await verifyMachine(dir);
      assert.equal(failReport.status, "FAIL");
      assert.equal(failReport.retryBudgetRemaining, 2);
      assert.equal(failReport.failures.length, 1);

      const failure = failReport.failures[0];
      assert.equal(failure.code, "COLLISION_INTERFERENCE");
      assert.deepEqual(failure.partIds, ["block-a", "block-b"]);
      assert.equal(failure.overlapAxis, "y");
      assert.equal(failure.measuredMm, -2.5);
      assert.ok(failure.suggestedFix.includes("transform.position[1]"));
      assert.ok(failure.suggestedFix.includes("+2.50 mm"));

      // Verify compact JSON payload (< 250 tokens ~= < 900 chars)
      const jsonLen = JSON.stringify(failReport).length;
      assert.ok(jsonLen < 900, `Payload too large: ${jsonLen} chars`);

      // Apply the suggested +2.50 mm delta (+0.50 mm clearance) to IR y and re-verify
      const fixedIr = structuredClone(baseIr);
      fixedIr.parts[1].transform.position = [0, 17.5 + 3.0, 0];
      await writeFile(
        path.join(dir, "machine.ir.json"),
        JSON.stringify(fixedIr, null, 2),
        "utf8",
      );

      const passReport = await verifyMachine(dir);
      assert.equal(passReport.status, "PASS");
      assert.deepEqual(passReport.failures, []);
      assert.ok(passReport.passedChecks.includes("CLEARANCE"));
      assert.ok(passReport.summary.minClearanceMm >= 0.49);
    } finally {
      await rm(dir, { recursive: true, force: true });
    }
  });

  it("checks expectedBoundsMm only when provided and catches DAG cycles", async () => {
    const dir = await createTempMachine(
      {
        schemaVersion: "1.0.0",
        machineId: "bounds-dag-fixture",
        title: "Bounds and DAG Fixture",
        units: "mm",
        kernel: "sculta",
        parts: [
          {
            partId: "part-a",
            subsystem: "core",
            sourceFile: "parts/part-a.sculta",
            expectedBoundsMm: [100, 100, 100],
            transform: { position: [0, 0, 0], rotationDeg: [0, 0, 0] },
            explodeVector: [0, 0, 0],
            explodeOrder: 0,
            callout: { label: "A", summary: "A", anchorLocal: [0, 0, 0] },
          },
          {
            partId: "part-b",
            subsystem: "core",
            sourceFile: "parts/part-b.sculta",
            transform: { position: [60, 0, 0], rotationDeg: [0, 0, 0] },
            explodeVector: [0, 0, 0],
            explodeOrder: 1,
            callout: { label: "B", summary: "B", anchorLocal: [0, 0, 0] },
          },
        ],
        mates: [],
        faultGraph: [
          {
            fromPartId: "part-a",
            toPartId: "part-b",
            faultMode: "fault-ab",
            severity: "critical",
            symptom: "A affects B",
          },
          {
            fromPartId: "part-b",
            toPartId: "part-a",
            faultMode: "fault-ba",
            severity: "critical",
            symptom: "Cycle back to A",
          },
        ],
      },
      {
        "parts/part-a.sculta": "units(\"mm\")\npart = box(20, 20, 20)",
        "parts/part-b.sculta": "units(\"mm\")\npart = box(20, 20, 20)",
      },
    );

    try {
      const report = await verifyMachine(dir);
      assert.equal(report.status, "FAIL");
      const codes = report.failures.map((f) => f.code);
      assert.ok(codes.includes("BOUNDS_MISMATCH"));
      assert.ok(codes.includes("DAG_CYCLE_DETECTED"));
    } finally {
      await rm(dir, { recursive: true, force: true });
    }
  });

  it("passes deterministic verification on templates/centrifugal-pump", async () => {
    const pumpDir = path.resolve(process.cwd(), "../../templates/centrifugal-pump");
    const report = await verifyMachine(pumpDir);
    assert.equal(report.status, "PASS", JSON.stringify(report.failures));
    assert.deepEqual(report.passedChecks, [
      "MANIFOLD",
      "DAG_INTEGRITY",
      "BOUNDS",
      "WALL_THICKNESS",
      "CLEARANCE",
    ]);
    assert.equal(report.summary.maxPenetrationMm, 0);
  });
});
