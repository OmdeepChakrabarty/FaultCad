---
name: faultcad
description: >-
  Generate, verify, and export 3D isometric machine assemblies (`model.glb` +
  `manifest.json`) with cascading fault graphs using compact Sculta-Pipe scripts
  and deterministic BVH clearance checks. Use when asked to model, inspect,
  verify, or export a multi-part mechanical or electromechanical system.
---

# FaultCAD Workflow

Build verified multi-part machines without visual guess-and-check loops by pairing
compact `Sculta-Pipe` part scripts with deterministic `faultcad` CLI/MCP gates.

## 4-Step Pipeline

1. **Decompose (`machine.ir.json`):** Define `parts[]` (`partId`, `subsystem`, `sourceFile`, Z-up `transform`, `explodeVector`, `explodeOrder`, `callout`), `mates[]` (fit tolerances), and acyclic `faultGraph[]` (`fromPartId -> toPartId`, `faultMode`, `severity`, `symptom`). Omit `expectedBoundsMm` unless enforcing a fixed envelope.
2. **Author Parts (`parts/<partId>.sculta`):** Write one watertight `Sculta-Pipe` file per part in `mm` (Z-up). Prefix intermediate helpers with `_` so only the final named part exports.
3. **Verify (`faultcad verify <dir> --json` or `fc_verify`):** Runs `MANIFOLD`, `DAG_INTEGRITY`, `WALL_THICKNESS`, `CLEARANCE` (`three-mesh-bvh`), and optional `BOUNDS`. If `status === "FAIL"`, apply the exact `overlapAxis` / `suggestedFix` delta to `machine.ir.json` or `.sculta` (stop if `retryBudgetRemaining === 0`).
4. **Export (`faultcad export <dir> --json` or `fc_export`):** Packs verified parts into `dist/model.glb` (`nodeName === partId`, Y-up `mm`) and `dist/manifest.json`. Preview via `pnpm --filter @faultcad/viewer dev`.

## Sculta-Pipe Primer (Z-up, `mm`)

```python
units("mm")                          # Required at top; comments use '#'
_base = box(80, 60, 12)              # Centered at origin; z in [-6, +6]
_boss = cyl(20, 30, segs=32)         # Z-axis cylinder; use rot(90,0,0) for Y-axis
_ring = pipe(40, 28, 16)             # Hollow cylinder (outer r=40, inner r=28)
_gear = gear(teeth=18, module=3.0, h=20, pressure_angle=20, bore=0)
_pins = cyl(5, 20) | move(30, 0, 0) | radial(4, r=0, axis=z)
_hole = cyl(10, 40, segs=24) | move(0, 0, 10)
part  = _base | add(_boss, at=(0, 0, 15)) | bevel("top_rim", 1.5) | cut(_hole)
```

- **Rules:** Every part must be closed/watertight (`WT=ok`). Rotate/translate primitives centered at `(0,0,0)` before `add()`/`cut()`. Leave explicit clearance (`>= 0.2 mm`) for unmated parts.
- **More syntax & schema:** Read [sculta-pipe-cheatsheet.md](./references/sculta-pipe-cheatsheet.md) or [manifest-schema.json](./references/manifest-schema.json) only if needed.
- **One-shot script:** Run [verify-machine.sh](./scripts/verify-machine.sh) `<machine-dir>` to verify and export in one call.
