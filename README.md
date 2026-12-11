# FaultCAD

**FaultCAD** is an open-source, agent-native system for generating verified 3D isometric machine illustrations (`model.glb` + `manifest.json`) with cascading fault-propagation visualization—engineered to run on **zero-GPU hardware** and **free-tier LLM token budgets** without slow multi-turn PNG visual audits.

![Single-Stage Centrifugal Pump Isometric View](templates/centrifugal-pump/dist/preview.png)

### Exploded Assemblies & Cascading Fault Propagation

| Centrifugal Pump (55% Exploded + Seal Fault) | Planetary Gearbox (55% Exploded + Sun Gear Fault) |
| :---: | :---: |
| ![Centrifugal Pump Fault Cascade](templates/centrifugal-pump/dist/preview-fault.png) | ![Planetary Gearbox Fault Cascade](templates/planetary-gearbox/dist/preview-fault.png) |

## How It Works

1. **System Decomposition (`machine.ir.json`)**: An agent decomposes a prompt into parts, fit tolerances (`mates[]`), explosion vectors, callout anchors, and a causal `faultGraph[]`.
2. **Compact Geometry DSL (`*.sculta`)**: Parts are authored in terse `Sculta-Pipe` (`mm`, Z-up) and compiled with `sculta-3d` WASM (`--strict`).
3. **Deterministic Audit Gate (`faultcad verify`)**: Replaces 15-minute visual inspection loops with `< 250`-token JSON receipts checking `MANIFOLD`, `DAG_INTEGRITY`, `WALL_THICKNESS`, `CLEARANCE` (`three-mesh-bvh`), and optional `BOUNDS`.
4. **Zero-LLM Isometric Viewer (`@faultcad/viewer`)**: Static React Three Fiber + Drei app rendering crisp technical edges, orthographic snap views, explode slider, X/Y/Z cutaway planes, callout pins, and client-side BFS cascading fault highlights.

## Quickstart

```bash
# 1. Install dependencies and build all packages + viewer
pnpm install
pnpm build

# 2. Verify and export the reference machines
pnpm faultcad verify templates/centrifugal-pump --json
pnpm faultcad export templates/centrifugal-pump --json

pnpm faultcad verify templates/planetary-gearbox --json
pnpm faultcad export templates/planetary-gearbox --json

# 3. Launch the static isometric viewer
pnpm viewer:dev
# Open http://localhost:5173/?machine=centrifugal-pump or ?machine=planetary-gearbox

# 4. Run headless Chromium smoke checks across both templates
pnpm smoke:viewer
```

## Agent Setup (Agent-Agnostic)

FaultCAD follows the open [Agent Skills](.agents/skills/faultcad/SKILL.md) standard and uses `faultcad <build|verify|manifest|export> --json` as its canonical interface so any shell-capable agent works with zero MCP setup.

Wire up skill paths (and optional 4-tool `faultcad-mcp` configs with `--mcp`) for your coding agent:

```bash
# Antigravity & Codex read .agents/skills/faultcad/ natively
# Wire Claude Code (.claude/skills/faultcad + .mcp.json), OpenCode, Gemini CLI, or all:
pnpm faultcad init-agent all --mcp --json
```

## Architecture & Packages

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — full technical blueprint
- `packages/ir` (`@faultcad/ir`) — Zod schemas for `FaultCADIR`, `AssemblyManifest`, and Z-up/Y-up transforms
- `packages/kernel-adapter` (`@faultcad/kernel-adapter`) — `ScultaAdapter` (`sculta-3d`) + `three-mesh-bvh` clearance engine
- `packages/bridge` (`@faultcad/bridge`) — CLI (`faultcad`), audit gate, `@gltf-transform/core` GLB packer, `init-agent`, and optional 4-tool `faultcad-mcp`
- `apps/viewer` (`@faultcad/viewer`) — static Three.js/R3F isometric viewer
- `templates/` — `centrifugal-pump` and `planetary-gearbox`
