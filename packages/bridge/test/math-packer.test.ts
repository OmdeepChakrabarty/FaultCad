import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { NodeIO } from "@gltf-transform/core";
import { ScultaAdapter } from "@faultcad/kernel-adapter";
import { packAssemblyGlb, zUpEulerToYUpQuat, zUpToYUp } from "../src/index.js";

describe("@faultcad/bridge math & glb-packer", () => {
  it("converts Z-up coordinates to Y-up", () => {
    assert.deepEqual(zUpToYUp([10, 20, 30]), [10, 30, -20]);
    const q = zUpEulerToYUpQuat([0, 0, 0]);
    assert.ok(Math.abs(q[3] - 1) < 1e-6);
  });

  it("packs Sculta part GLBs in mm with nodeName === partId", async () => {
    const adapter = new ScultaAdapter();
    const spec = {
      partId: "test-block",
      subsystem: "housing",
      sourceFile: "parts/test-block.sculta",
      colorHex: "#336699",
      transform: { position: [0, 0, 10] as [number, number, number], rotationDeg: [0, 0, 0] as [number, number, number] },
      explodeVector: [0, 0, 20] as [number, number, number],
      explodeOrder: 1,
      callout: { label: "Test", summary: "Test block", anchorLocal: [0, 0, 0] as [number, number, number] },
    };

    const compiled = await adapter.compilePart({
      spec,
      sourceCode: "part = box(40, 20, 10)",
    });

    const packed = await packAssemblyGlb([{ spec, compiled }]);
    assert.ok(packed.glbBytes.byteLength > 100);

    // Z-up [40, 20, 10] moved by [0, 0, 10] -> Y-up x:[-20,20], y:[5,15], z:[-10,10]
    assert.ok(Math.abs(packed.boundingBoxMm.min[0] - -20) < 0.05);
    assert.ok(Math.abs(packed.boundingBoxMm.max[0] - 20) < 0.05);
    assert.ok(Math.abs(packed.boundingBoxMm.min[1] - 5) < 0.05);
    assert.ok(Math.abs(packed.boundingBoxMm.max[1] - 15) < 0.05);

    const io = new NodeIO();
    const doc = await io.readBinary(packed.glbBytes);
    const nodeNames = doc.getRoot().listNodes().map((n) => n.getName());
    assert.deepEqual(nodeNames, ["test-block"]);
  });
});
