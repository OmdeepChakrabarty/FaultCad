import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { AssemblyManifestSchema, FaultCADIRSchema } from "../src/index.js";

describe("@faultcad/ir schemas", () => {
  it("parses FaultCADIR without expectedBoundsMm", () => {
    const parsed = FaultCADIRSchema.parse({
      schemaVersion: "1.0.0",
      machineId: "centrifugal-pump",
      title: "Single-Stage Centrifugal Pump",
      units: "mm",
      parts: [
        {
          partId: "volute-casing",
          subsystem: "housing",
          sourceFile: "parts/volute-casing.sculta",
          explodeVector: [0, 0, -40],
          explodeOrder: 1,
          callout: {
            label: "Volute Casing",
            summary: "Spiral pressure housing",
            anchorLocal: [0, 0, 0],
          },
        },
      ],
    });
    assert.equal(parsed.parts[0].expectedBoundsMm, undefined);
    assert.equal(parsed.kernel, "sculta");
  });

  it("rejects non-kebab partId", () => {
    assert.throws(() =>
      FaultCADIRSchema.parse({
        schemaVersion: "1.0.0",
        machineId: "test_machine",
        title: "Test",
        units: "mm",
        parts: [],
      }),
    );
  });

  it("validates AssemblyManifest", () => {
    const manifest = AssemblyManifestSchema.parse({
      schemaVersion: "1.0.0",
      machineId: "centrifugal-pump",
      title: "Single-Stage Centrifugal Pump",
      units: "mm",
      boundingBox: { min: [-50, -50, -50], max: [50, 50, 50] },
      parts: [
        {
          partId: "impeller",
          nodeName: "impeller",
          subsystem: "rotor",
          explodeVector: [0, 0, 30],
          explodeOrder: 2,
          callout: {
            label: "Impeller",
            summary: "6-vane radial impeller",
            anchorWorld: [0, 0, 0],
          },
        },
      ],
      faultGraph: {
        edges: [
          {
            fromPartId: "impeller",
            toPartId: "volute-casing",
            faultMode: "cavitation-erosion",
            severity: "degraded",
            symptom: "Reduced discharge head",
          },
        ],
      },
      verificationReceipt: {
        engine: "sculta-strict",
        watertight: true,
        minClearanceMm: 0.5,
        maxPenetrationMm: 0,
        passed: true,
        irHash: "abc12345",
        verifiedAt: new Date().toISOString(),
      },
    });
    assert.equal(manifest.parts[0].nodeName, "impeller");
  });
});
