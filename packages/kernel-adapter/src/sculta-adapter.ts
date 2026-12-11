import { loadSculta, type ScultaEngine } from "sculta-3d";
import type { CompilePartInput, CompiledPartResult, GeometryKernel } from "./types.js";

/**
 * Primary FaultCAD geometry kernel backed by `sculta-3d` (WASM).
 * Compiles each part in strict millimeter mode (`--strict --unit mm`)
 * and extracts topological + wall-thickness invariants.
 */
export class ScultaAdapter implements GeometryKernel {
  readonly name = "sculta";
  private enginePromise: Promise<ScultaEngine> | null = null;

  private getEngine(): Promise<ScultaEngine> {
    if (!this.enginePromise) {
      this.enginePromise = loadSculta();
    }
    return this.enginePromise;
  }

  async compilePart(input: CompilePartInput): Promise<CompiledPartResult> {
    const engine = await this.getEngine();
    const session = engine.createSession();

    try {
      session.setUnit("mm");
      const obs = session.eval(input.sourceCode, {
        dialect: "pipe",
        strict: true,
        unit: "mm",
      });

      const partKeys = Object.keys(obs.parts);
      if (!obs.ok || partKeys.length === 0) {
        throw new Error(
          `Sculta strict compilation failed for "${input.spec.partId}": ${obs.text || "no geometry produced"}`,
        );
      }

      const scultaPartName = obs.parts[input.spec.partId]
        ? input.spec.partId
        : partKeys[partKeys.length - 1];

      const inv = obs.parts[scultaPartName];
      if (!inv.watertight || inv.non_manifold_edges > 0 || inv.boundary_edges > 0) {
        throw new Error(
          `Part "${input.spec.partId}" is not strictly manifold/watertight ` +
            `(WT=${inv.watertight}, NM=${inv.non_manifold_edges}, B=${inv.boundary_edges}).`,
        );
      }

      let minWallMm: number | null = null;
      try {
        const feat = session.features(scultaPartName);
        minWallMm = feat.features.wall_thickness?.min ?? null;
      } catch {
        // Feature extraction is advisory in Phase 1; enforced in Phase 2 gate.
      }

      const glbBytes = session.exportBytes("glb", { part: scultaPartName });

      return {
        partId: input.spec.partId,
        scultaPartName,
        glbBytes,
        elapsedMs: obs.elapsed_ms,
        warnings: obs.warnings,
        invariants: {
          watertight: inv.watertight,
          nonManifoldEdges: inv.non_manifold_edges,
          boundaryEdges: inv.boundary_edges,
          degenerateFaces: inv.degenerate_faces,
          nanVerts: inv.nan_verts,
          verts: inv.verts,
          faces: inv.faces,
          tris: inv.tris,
          volumeMm3: inv.volume,
          bboxMinMm: inv.bbox_min,
          bboxMaxMm: inv.bbox_max,
          sizeMm: inv.size,
          minWallMm,
        },
      };
    } finally {
      session.free();
    }
  }
}
