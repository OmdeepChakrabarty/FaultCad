# FaultCAD Architecture & Technical Blueprint

> **Status:** Draft Blueprint (Pre-Scaffolding)  
> **Target Audience:** Contributors, Coding Agents (Antigravity, Claude Code, OpenCode, Gemini CLI, Codex)  
> **Design Target:** Zero-GPU, low-RAM (<512 MB runtime), free-tier LLM token budget (<1,500 tokens fixed skill+tool overhead)

FaultCAD is an open-source, agent-native system for turning plain-English descriptions of real-world machines and complex mechanical/electromechanical systems into verified, interactive 3D isometric illustrations with cascading fault-propagation visualization.

Instead of forcing an LLM into 15–20 minute multi-turn PNG visual audits (as in prompt-only SVG/WebGL illustration skills like `wheresryan22/anatomy`), FaultCAD separates **semantic decomposition & compact DSL authoring** (LLM) from **geometric compilation, deterministic clearance/watertightness verification, and interactive rendering** (Rust/WASM kernels + static Three.js viewer).

---

## 1. Greenfield Initialization & Monorepo Layout

The workspace begins empty (containing only `.git/`). Phase 1 initializes a lightweight **pnpm monorepo** using TypeScript + precompiled Rust/WASM npm dependencies (`sculta-3d`, optional `vcad-kernel-wasm`) so contributors on zero-GPU or low-spec machines do not need a full Rust/C++ toolchain to build or run FaultCAD.

```text
FaultCad/
├── .git/
├── .gitignore
├── .editorconfig
├── AGENTS.md                           # Single source of truth for all coding agents
├── CLAUDE.md                           # 1-line pointer referencing AGENTS.md (Claude Code)
├── package.json                        # Root workspace scripts (build, verify, smoke:viewer, viewer:dev)
├── pnpm-workspace.yaml                 # Workspace globs: packages/*, apps/*
├── tsconfig.base.json                  # Strict TS config shared across packages
│
├── .agents/
│   └── skills/
│       └── faultcad/                   # Open Agent Skills standard progressive-disclosure skill
│           ├── SKILL.md                # <500 lines, <24 KB (~900 tok) workflow + 18-line Sculta-Pipe primer
│           ├── scripts/
│           │   ├── verify-machine.sh   # Deterministic build + audit + manifest check
│           │   ├── smoke-view.sh       # Static viewer Playwright smoke-test wrapper
│           │   └── link-skills.sh      # Symlinks skill to .claude/, .gemini/, .opencode/
│           └── references/
│               ├── sculta-pipe-cheatsheet.md   # Extended on-demand DSL reference
│               └── manifest-schema.json        # JSON Schema Draft 2020-12
│
├── packages/
│   ├── ir/                             # @faultcad/ir: IR & Manifest types + Zod validators
│   │   ├── package.json
│   │   └── src/
│   │       ├── ir.ts                   # MachineIR (parts, mates, explosion, fault DAG)
│   │       ├── manifest.ts             # AssemblyManifest runtime schema
│   │       └── index.ts
│   │
│   ├── kernel-adapter/                 # @faultcad/kernel-adapter: Pluggable geometry/audit backends
│   │   ├── package.json
│   │   └── src/
│   │       ├── types.ts                # GeometryKernel & VerificationKernel interfaces
│   │       ├── sculta-adapter.ts       # Primary authoring adapter (sculta-3d WASM/CLI)
│       │       ├── vcad-adapter.ts         # Optional B-Rep clearance/receipt adapter (vcad-kernel-wasm)
│   │       ├── mesh-clearance.ts       # Deterministic BVH mesh interference check (three-mesh-bvh)
│   │       └── index.ts
│   │
│   └── bridge/                         # @faultcad/bridge: CLI-first runner + optional 4-tool MCP
│       ├── package.json
│       └── src/
│           ├── cli.ts                  # Canonical `faultcad build|verify|manifest|export|init-agent --json`
│           ├── init-agent.ts           # Wires skill symlinks & MCP configs (claude|codex|opencode|antigravity|all)
│           ├── mcp-server.ts           # Optional stdio MCP (`fc_build`, `fc_verify`, `fc_manifest`, `fc_export`)
│           ├── gate.ts                 # Deterministic audit pipeline + compact JSON error formatter
│           ├── glb-packer.ts           # Packs verified part GLBs via @gltf-transform/core with nodeName=partId
│           └── index.ts
│
├── apps/
│   └── viewer/                         # @faultcad/viewer: Static Three.js + R3F isometric app
│       ├── package.json
│       ├── index.html
│       ├── vite.config.ts
│       └── src/
│           ├── App.tsx
│           ├── state/useFaultStore.ts  # Selected part, explode t, cutaways, fault BFS state
│           ├── scene/
│           │   ├── IsometricRig.tsx    # True orthographic isometric camera + snap views
│           │   ├── MachineModel.tsx    # GLB node binder, explode offsets, edge shading, cutaways
│           │   └── CalloutPins.tsx     # Screen-projected pins synced to exploded anchors
│           └── ui/
│               ├── Toolbar.tsx         # Explode slider, view presets, cutaway toggles
│               └── FaultInspector.tsx  # Part specs & cascading fault propagation inspector
│
├── templates/                          # Verified reference machines (input DSL + dist GLB/JSON)
│   ├── centrifugal-pump/               # Phase 1 primary template (clean clearances, cutaway + fault cascade)
│   │   ├── machine.ir.json
│   │   ├── parts/*.sculta
│   │   └── dist/{model.glb,manifest.json}
│   └── planetary-gearbox/              # Phase 3 secondary template
│       └── ...
│
└── docs/
    └── ARCHITECTURE.md                 # This blueprint
```

### Git & Workspace Initialization Plan (Phase 1)
- Initialize `.gitignore` (excluding `node_modules/`, `dist/`, `.vite/`, `*.tmp.glb`, `.faultcad-cache/`).
- Pin Node `>= 20` and `pnpm >= 9` in `package.json` (`engines` + `packageManager`) for predictable WASM support without native compilation.
- Keep `templates/*/dist/` committed for instant zero-build viewer demos and regression smoke tests.

---

## 2. System Architecture & End-to-End Pipeline

FaultCAD enforces a strict boundary between **probabilistic LLM reasoning** (decomposition, parametric intent, failure semantics) and **deterministic geometric computation** (mesh booleans, watertightness, clearance math, GLB assembly, and 3D rendering).

```mermaid
flowchart LR
    A["1. Plain-English Prompt"] --> B["2. System Decomposition<br/>(LLM: MachineIR + Fault DAG)"]
    B --> C["3. Compact Geometry DSL<br/>(LLM: Sculta-Pipe per part)"]
    C --> D{"4. Deterministic Audit Gate<br/>(Zero LLM: Sculta + Clearance + Schema)"}
    D -- "Fail: Compact JSON Error (~150 tok)" --> C
    D -- "Pass: Receipt Verified" --> E["5. GLB + Manifest Export<br/>(Deterministic Packer)"]
    E --> F["6. Interactive Isometric Viewer<br/>(Three.js / R3F, Zero Runtime LLM)"]
```

### Stage-by-Stage Responsibility Split

| Stage | Executor | Inputs | Outputs | Why This Boundary Exists |
| :--- | :--- | :--- | :--- | :--- |
| **1. Intent** | User | Natural language machine description | Prompt / constraints | Captures target machine, key moving/static parts, and failure modes. |
| **2. System Decomposition** | **LLM Agent** | User prompt + `SKILL.md` | `machine.ir.json` | LLMs excel at naming subsystems, estimating proportions, defining explosion vectors, and authoring causal fault graphs. |
| **3. Compact Geometry DSL** | **LLM Agent** | `machine.ir.json` part specs | `parts/<partId>.sculta` | `Sculta-Pipe` expresses beveled/shelled/bored solids in 5–20 terse tokens using semantic selectors (`top_rim`, `vertical`) rather than fragile vertex indices. |
| **4. Deterministic Gate** | **Deterministic Engine** (`@faultcad/bridge`) | `machine.ir.json` + `*.sculta` | `VerificationReceipt` or compact JSON failure payload | Replaces slow multi-turn visual PNG audits with millisecond math checks (manifoldness, wall thickness, AABB/BVH/B-Rep clearance). |
| **5. GLB + Manifest Export** | **Deterministic Engine** (`@faultcad/bridge`) | Verified part meshes + `machine.ir.json` | `dist/model.glb` + `dist/manifest.json` | Guarantees 1:1 `partId <-> GLB nodeName` binding and validates manifest schema before the viewer ever sees the bundle. |
| **6. Interactive Viewer** | **Browser Runtime** (`@faultcad/viewer`) | `model.glb` + `manifest.json` | Interactive isometric canvas + fault cascade UI | **Zero LLM calls at runtime.** Runs smoothly on CPU/integrated graphics via flat/edge technical shading. |

---

## 3. Stack Integration Strategy (Avoiding Bloat)

### Evaluation of Candidate Engines

| Criterion | `wrong-nebula/sculta` (`sculta-3d`) | `muni-works/vcad` (`vcad-kernel-wasm`) | `n3r/AgentCAD` (`build123d` / OCCT) |
| :--- | :--- | :--- | :--- |
| **Binary / WASM Size** | ~0.8–1.0 MB WASM (~1.7 MB native) | Modular Rust/WASM crates; larger B-Rep stack | Hundreds of MB (Python + OpenCASCADE) |
| **Cold Start / RAM** | ~15 ms startup, ~6–14 MB RAM | Fast Rust/WASM startup, moderate RAM | Slow multi-second Python/OCCT cold start |
| **Agent DSL Density** | `Sculta-Pipe`: ultra-terse (`box \| bevel \| cut`) | `Loon` Lisp dialect (`.loon`) | Verbose Python (`build123d`) |
| **MCP Tool Footprint** | ~720–900 tokens (4 tools: `eval`, `inspect`, `tx`, `export`) | ~140 tools in `@vcad/mcp` (far exceeds 1,500-token budget) | CLI loop (`init -> precheck -> build -> validate`) |
| **Verification & Assemblies** | `--strict` manifoldness, `inspect`, `lint` | Native B-Rep mates, `joint`, `exploded`, `check_clearance`, `build_receipt` | OCCT solid checks via Python |

### Architectural Decision: Sculta Primary + FaultCAD Thin Bridge + Pluggable `vcad` Verification Adapter

1. **Do NOT expose `@vcad/mcp` (~140 tools) or Python/OCCT (`n3r/AgentCAD`) to the LLM.** Exposing `@vcad/mcp` directly would consume thousands of tokens per turn before the agent writes a single line of geometry, breaking free-tier token budgets. `AgentCAD` requires Python + OpenCASCADE, violating zero-GPU/low-RAM portability.
2. **Adopt `sculta-3d` as the Primary Geometry Authoring Kernel.** Its `Sculta-Pipe` DSL, semantic selectors, ~1 MB WASM footprint, and built-in `--strict` manifoldness + `inspect`/`lint` diagnostics give FaultCAD sub-second part generation.
3. **CLI-First Architecture with an Optional 4-Tool MCP Layer (`@faultcad/bridge`).**
   - **Canonical Interface (`faultcad <cmd> --json`):** `faultcad build`, `faultcad verify`, `faultcad manifest`, `faultcad export`, and `faultcad init-agent [claude|codex|opencode|antigravity|all]` run as standard CLI commands emitting compact JSON, so any shell-capable agent works out of the box with **zero MCP setup**.
   - **Optional MCP Facade (`faultcad-mcp`):** For MCP-capable clients, `faultcad-mcp` wraps the exact same handlers as 4 schema-minimized tools (`fc_build`, `fc_verify`, `fc_manifest`, `fc_export`) backed by `@faultcad/kernel-adapter`.
4. **Use `vcad-kernel-wasm` Strictly as an Optional Pluggable `VerificationKernel` Adapter (Tier 2).**
   - **Tier 1 (Default, Zero-Extra-Deps):** `ScultaAdapter` compiles each part with `--strict`, extracts `inspect`/`lint` metrics, and `mesh-clearance.ts` uses `three-mesh-bvh` to run deterministic BVH triangle-mesh distance & penetration checks across all positioned parts in the assembly (respecting declared `mates[]` clearances).
   - **Tier 2 (`VcadWasmAdapter`):** When exact B-Rep clearance (`check_clearance`), DFM checks (`dfm_check`), or cryptographic/hash-bound `build_receipt` validation are enabled in `machine.ir.json`, the adapter invokes `vcad-kernel-wasm` deterministically *behind* `fc_verify` without adding a single token to the LLM's tool schema.
   - **`AgentCadAdapter` (Out-of-Band Fallback Only):** Not installed by default; documented only as a plugin interface if a future user needs industrial AP214 NURBS surfacing.

### Kernel-Agnostic Intermediate Representation (`FaultCADIR`)

Every authoring engine compiles into a canonical intermediate representation (`machine.ir.json`) before verification or GLB packing:

```typescript
export interface FaultCADIR {
  schemaVersion: "1.0.0";
  machineId: string;
  title: string;
  units: "mm";
  kernel: "sculta" | "loon-vcad";
  parts: IRPartSpec[];
  mates: IRMateConstraint[];       // Allowed contact/fit tolerances (e.g., shaft-in-bore)
  faultGraph: IRFaultEdge[];       // Causal propagation edges between partIds
}

export interface IRPartSpec {
  partId: string;                  // Kebab-case unique ID, becomes GLB nodeName
  subsystem: string;               // Logical grouping for color & isolation
  sourceFile: string;              // e.g. "parts/impeller.sculta"
  transform: {
    position: [number, number, number];
    rotationDeg: [number, number, number];
  };
  expectedBoundsMm?: [number, number, number]; // Optional [dx, dy, dz] envelope sanity check (omit to avoid resize drift)
  minWallMm?: number;
  explodeVector: [number, number, number];
  explodeOrder: number;            // 0 = stationary base, 1..N = outward sequence
  callout: {
    label: string;
    summary: string;
    nominalSpec?: string;
    anchorLocal: [number, number, number];
  };
}

export interface IRMateConstraint {
  partA: string;
  partB: string;
  fitType: "clearance" | "sliding" | "press" | "fastened";
  minGapMm: number;                // Negative allowed only for explicit press/thread overlap
  maxOverlapMm: number;
}
```

Because `FaultCADIR` owns transforms, mates, explosion vectors, callouts, and fault links, switching a part from `sculta` to `vcad` changes only `sourceFile` and `kernel`—neither the viewer nor the agent skill changes.

---

## 4. Agent-Agnostic Skill & Token-Budget Contract

FaultCAD adheres strictly to the open **Agent Skills** format (`.agents/skills/<name>/SKILL.md` with progressive disclosure) and uses root `AGENTS.md` as the single source of truth (plus a 1-line `CLAUDE.md` referencing `AGENTS.md`). `SKILL.md` contains **zero** vendor-specific slash commands, lifecycle hooks, or subagent assumptions so it works identically across Claude Code, OpenCode, Codex CLI, Antigravity, and Gemini CLI.

### Token-Budget Allocation (Target: `< 1,500` Tokens Fixed Overhead)

Borrowed from compact schema patterns cataloged in `mlightcad/awesome-cad-agent`:
- **CLI-First, MCP-Optional:** Shell-capable agents invoke `faultcad build|verify|manifest|export --json` directly (`~0` schema tokens). When `faultcad-mcp` is optionally enabled, it exposes 4 flat tools (`fc_build`, `fc_verify`, `fc_manifest`, `fc_export`).
- `SKILL.md` includes a **concise ~15–20 line `Sculta-Pipe` grammar primer inline** so agents avoid Turn-1 syntax errors without fetching `references/`, while keeping full documentation in `references/` on-demand.

| Component | Byte / Line Cap | Target Token Budget | Loaded When |
| :--- | :--- | :--- | :--- |
| `faultcad-mcp` 4-tool JSON schemas (optional) | ~1.8 KB | ~450–550 tokens | Only if MCP server enabled |
| `.agents/skills/faultcad/SKILL.md` (incl. 18-line DSL primer) | `< 300` lines, `< 12 KB` (under 500L / 24KB) | ~850–950 tokens | Skill activated |
| **Total Always-Loaded Overhead** | — | **~850 tok (CLI) / ~1,400 tok (MCP)** | Active modeling turn |
| `references/sculta-pipe-cheatsheet.md` | `< 4 KB` | ~0 tokens (on-demand) | Only if advanced primitives needed |
| `references/manifest-schema.json` | `< 6 KB` | ~0 tokens (on-demand) | Validated deterministically by CLI |

### Canonical CLI & Optional MCP Contract

| CLI Command (Canonical) | Optional MCP Tool | Input / Flags | Purpose |
| :--- | :--- | :--- | :--- |
| `faultcad build <dir> --json` | `fc_build` | `[--parts a,b]` | Compiles `*.sculta` parts via `sculta-3d` (`--strict --unit mm`) and caches part `.glb` + inspect stats. |
| `faultcad verify <dir> --json` | `fc_verify` | `[--mode fast\|brep]` | Runs the deterministic audit gate (watertightness, wall thickness, `three-mesh-bvh` / `vcad` clearance, DAG check). |
| `faultcad manifest <dir> --json` | `fc_manifest` | — | Validates `machine.ir.json`, computes assembly bounding box, and writes `dist/manifest.json` with verification receipt. |
| `faultcad export <dir> --json` | `fc_export` | `[--out <dir>]` | Packs verified parts via `@gltf-transform/core` into `dist/model.glb` (`nodeName = partId`) + `dist/manifest.json`. |
| `faultcad init-agent <target>` | — | `claude\|codex\|opencode\|antigravity\|all` | Automatically creates skill symlinks (`.claude/skills/faultcad`, etc.) and optional MCP config entries. |

### Cross-Agent Portability

- **Open Standard Root:** `.agents/skills/faultcad/SKILL.md` + `AGENTS.md` + 1-line `CLAUDE.md` (`See AGENTS.md for project instructions.`).
- **One-Command Wiring (`faultcad init-agent` / `scripts/link-skills.sh`):** Creates relative symlinks for Claude Code (`.claude/skills/faultcad`), Gemini CLI (`.gemini/skills/faultcad`), and OpenCode (`.opencode/skill/faultcad`), and optionally registers `faultcad-mcp` in the target agent's config—while Codex CLI and Antigravity read `.agents/skills/faultcad/` directly.

### Assembly & Fault Manifest JSON Schema (`dist/manifest.json`)

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "FaultCAD Assembly & Fault Manifest",
  "type": "object",
  "required": ["schemaVersion", "machineId", "title", "units", "boundingBox", "parts", "faultGraph", "verificationReceipt"],
  "properties": {
    "schemaVersion": { "const": "1.0.0" },
    "machineId": { "type": "string", "pattern": "^[a-z0-9-]+$" },
    "title": { "type": "string" },
    "units": { "const": "mm" },
    "boundingBox": {
      "type": "object",
      "required": ["min", "max"],
      "properties": {
        "min": { "type": "array", "items": { "type": "number" }, "minItems": 3, "maxItems": 3 },
        "max": { "type": "array", "items": { "type": "number" }, "minItems": 3, "maxItems": 3 }
      }
    },
    "parts": {
      "type": "array",
      "minItems": 1,
      "items": {
        "type": "object",
        "required": ["partId", "nodeName", "subsystem", "explodeVector", "explodeOrder", "callout"],
        "properties": {
          "partId": { "type": "string", "pattern": "^[a-z0-9-]+$" },
          "nodeName": { "type": "string" },
          "parentId": { "type": ["string", "null"] },
          "subsystem": { "type": "string" },
          "colorHex": { "type": "string", "pattern": "^#[0-9a-fA-F]{6}$" },
          "explodeVector": { "type": "array", "items": { "type": "number" }, "minItems": 3, "maxItems": 3 },
          "explodeOrder": { "type": "integer", "minimum": 0 },
          "cutawayGroup": { "type": "string" },
          "callout": {
            "type": "object",
            "required": ["label", "summary", "anchorWorld"],
            "properties": {
              "label": { "type": "string" },
              "summary": { "type": "string" },
              "nominalSpec": { "type": "string" },
              "anchorWorld": { "type": "array", "items": { "type": "number" }, "minItems": 3, "maxItems": 3 }
            }
          }
        }
      }
    },
    "faultGraph": {
      "type": "object",
      "required": ["edges"],
      "properties": {
        "edges": {
          "type": "array",
          "items": {
            "type": "object",
            "required": ["fromPartId", "toPartId", "faultMode", "severity", "symptom"],
            "properties": {
              "fromPartId": { "type": "string" },
              "toPartId": { "type": "string" },
              "faultMode": { "type": "string" },
              "severity": { "enum": ["critical", "degraded", "warning"] },
              "mechanism": { "type": "string" },
              "symptom": { "type": "string" }
            }
          }
        }
      }
    },
    "verificationReceipt": {
      "type": "object",
      "required": ["engine", "watertight", "minClearanceMm", "maxPenetrationMm", "passed", "irHash"],
      "properties": {
        "engine": { "enum": ["sculta+bvh", "sculta+vcad-brep"] },
        "watertight": { "type": "boolean" },
        "minClearanceMm": { "type": "number" },
        "maxPenetrationMm": { "type": "number" },
        "passed": { "type": "boolean" },
        "irHash": { "type": "string" },
        "verifiedAt": { "type": "string", "format": "date-time" }
      }
    }
  }
}
```

---

## 5. Deterministic Audit Loop (Replacing 15-Minute Visual Audits)

In `wheresryan22/anatomy`-style workflows, agents render PNGs, inspect them via vision tokens, guess why two parts clip, edit coordinates, and re-render 5–10 times. FaultCAD replaces visual guessing with a **4-stage deterministic gate** (`fc_verify`) that executes in `< 1–2s` on CPU.

### Audit Gate Checks

1. **Part Manifold & Topology Gate (`sculta eval --strict` + `sculta inspect`)**
   - Rejects non-manifold edges, open boundary loops, inverted normals, or zero-volume parts.
   - Verifies Euler genus and non-degenerate triangle count.
2. **Optional Envelope & Wall-Thickness Gate (`sculta inspect` + `sculta lint`)**
   - When `IRPartSpec.expectedBoundsMm` is explicitly provided, compares actual part `[dx, dy, dz]` against it (default tolerance $\pm 15\%$); omitted by default so iterative part resizing never trips duplicate-source-of-truth `BOUNDS` errors.
   - Verifies minimum wall thickness $p_{01} \ge \text{minWallMm}$ (default `0.8 mm`).
3. **Assembly Clearance & Interference Gate (`three-mesh-bvh` or `vcad` `check_clearance`)**
   - Performs broad-phase AABB overlap pruning across all positioned parts, followed by narrow-phase BVH triangle-mesh intersection & signed-distance checks via `three-mesh-bvh` (or `vcad` B-Rep `check_clearance` in `brep` mode).
   - Consults `IRMateConstraint[]`:
     - Unmated pairs with penetration `> 0.05 mm` fail with `COLLISION_INTERFERENCE`.
     - Mated pairs violating `[minGapMm, maxOverlapMm]` fail with `MATE_CLEARANCE_VIOLATION`.
   - Computes exact minimum separation vector `(dx, dy, dz)` between colliding bounding/mesh regions so the agent knows *which axis and how many millimeters* to shift.
4. **Manifest & Fault DAG Integrity Gate**
   - Verifies every `partId` exists in the packed GLB, every `faultGraph.edges` endpoint resolves to a valid `partId`, and `irHash` matches the last verified build (stale receipts fail closed, matching `vcad`'s `Stale` receipt discipline).

### Compact JSON Error Payload (Target: `< 250` Tokens)

On failure, `fc_verify` returns **only** structured actionable deltas—never raw mesh dumps, stack traces, or images:

```json
{
  "status": "FAIL",
  "irHash": "9f3a1c2e",
  "passedChecks": ["MANIFOLD", "BOUNDS", "DAG_INTEGRITY"],
  "failures": [
    {
      "code": "COLLISION_INTERFERENCE",
      "partIds": ["sun-gear", "planet-carrier"],
      "measuredMm": -1.85,
      "expectedMm": ">= 0.20",
      "overlapAxis": "z",
      "suggestedFix": "Shift planet-carrier transform.position[2] by +2.05 mm or trim sun-gear boss height."
    }
  ],
  "retryBudgetRemaining": 2
}
```

With exact axis and millimeter deltas, the agent self-corrects in **1–2 deterministic turns** and stops immediately if `retryBudgetRemaining === 0` to avoid infinite token burn.

---

## 6. Interactive Isometric Viewer Architecture

`@faultcad/viewer` (`apps/viewer`) is a static React + Three.js + React Three Fiber + Drei web application. It requires **no backend** and **zero LLM calls at runtime**.

### Rendering & UX Mechanics

1. **True Isometric Orthographic Camera Rig (`IsometricRig.tsx`)**
   - Uses R3F `<OrthographicCamera makeDefault position={[d, d, d]} zoom={...} />` aimed at the assembly bounding-box center so parallel lines never converge in true isometric projection ($\approx 35.264^\circ$ elevation, $45^\circ$ azimuth).
   - `<OrbitControls enableDamping />` lets users inspect angles freely, paired with 1-click snap buttons (`Iso`, `Front`, `Top`, `Side`, `Fit`).
2. **Zero-GPU Technical Illustration Shading (`MachineModel.tsx`)**
   - **No PBR environment maps, dynamic shadow maps, or post-processing SSAO/bloom**—ensuring 60 FPS on CPU software WebGL / integrated laptop GPUs.
   - Uses flat/lambert subsystem colors (`MeshLambertMaterial` with 2-point hemisphere + directional key light) overlaid with `<Edges threshold={18} color="#18181b" />` from `@react-three/drei` for crisp CAD-style silhouette and crease lines.
3. **Exploded View, Isolation & Cutaways**
   - **Explode Slider ($t \in [0, 1]$):** Smoothly interpolates each GLB mesh node's local position:
     $$\mathbf{p}_i(t) = \mathbf{p}_{i,0} + t \cdot (1 + 0.15 \cdot \text{explodeOrder}_i) \cdot \mathbf{v}_{\text{explode}, i}$$
   - **Part Isolation:** Selecting a part sets `opacity: 0.12` + `depthWrite: false` on unrelated subsystems while keeping the active fault chain opaque.
   - **Cutaway Clipping Planes:** Three optional axis-aligned `THREE.Plane` instances (`X`, `Y`, `Z` sliders) enabled via `gl.localClippingEnabled = true` to slice housings open and reveal internal gears/impellers.
4. **Callout Pins (`CalloutPins.tsx`)**
   - Projects each part's `callout.anchorWorld + explodeOffset(t)` into screen coordinates via HTML/SVG leader lines, hidden cleanly when the user hides annotations or during rapid orbit.
5. **Cascading Fault-State Highlighting (`useFaultStore.ts` + `FaultInspector.tsx`)**
   - Clicking any part (or choosing a fault entry) treats that `partId` as the **Fault Origin** and runs a deterministic client-side BFS over `manifest.faultGraph.edges`:
     - **Depth 0 (Origin):** Crimson highlight (`#dc2626`)
     - **Depth 1 (Direct Downstream):** Amber highlight (`#d97706`)
     - **Depth 2+ (Cascading Downstream):** Yellow highlight (`#eab308`)
     - **Unaffected Parts:** Neutral muted slate (`opacity: 0.25`)
   - `FaultInspector.tsx` renders the causal chain (`Origin -> Mechanism -> Symptom`) and nominal tolerances directly from `manifest.json`.

### Portable Browser Smoke-Test Plan (`pnpm smoke:viewer`)

After every viewer or template build, any agent or CI pipeline runs `pnpm smoke:viewer` (headless Playwright/Chromium script against `vite preview` serving `templates/centrifugal-pump/dist`):
1. **Boot & WebGL Health:** Open viewer URL; assert zero `console.error` / `pageerror` messages and confirm `<canvas>` bounding box `width > 300 && height > 200`.
2. **Asset Load:** Assert `manifest.json` and `model.glb` return HTTP `200` and the part list in the UI matches `manifest.parts.length`.
3. **Explode & Cutaway Check:** Move the Explode slider from `0` to `1` and verify UI state updates (`100%`) without WebGL context loss.
4. **Fault Cascade Check:** Click a known origin part (e.g., `mechanical-seal`) in the parts list/canvas and assert downstream affected part badges appear with expected severity labels (`critical` / `degraded`).

---

## 7. Phased MVP Roadmap

### Phase 1: Empty-Repo Scaffold + Single-Machine CLI/WASM Build + Basic Isometric Viewer
- **Deliverables:**
  - Verify `sculta-3d` & `vcad-kernel-wasm` npm/WASM exports under *Assumptions to Verify*.
  - Initialize `.gitignore`, `package.json`, `pnpm-workspace.yaml`, `tsconfig.base.json`, `AGENTS.md`, and 1-line `CLAUDE.md`.
  - Implement `@faultcad/ir` schemas (with optional `expectedBoundsMm`) and `@faultcad/kernel-adapter` (`ScultaAdapter` wrapping `sculta-3d`).
  - Implement `@faultcad/bridge` canonical CLI (`build`, `export`, `--json`) and `glb-packer.ts` using `@gltf-transform/core`.
  - Build `templates/centrifugal-pump` using `Sculta-Pipe` (clean clearances, cutaway housing, impeller, shaft, seal, bearings).
  - Scaffold `@faultcad/viewer` with true isometric orthographic camera, `<Edges>` technical shading, and GLB + manifest loading, plus `pnpm smoke:viewer` (headless Playwright).
- **Verification Checkpoints:**
  - `pnpm install && pnpm build` succeeds cleanly with zero TypeScript errors.
  - `pnpm faultcad export templates/centrifugal-pump --json` emits valid `model.glb` + `manifest.json`.
  - `pnpm smoke:viewer` confirms `<canvas>` renders the centrifugal pump with zero console errors.

### Phase 2: Automated Deterministic Clearance Gate + Exploded Assemblies
- **Deliverables:**
  - Implement `mesh-clearance.ts` using `three-mesh-bvh` and optional `vcad-adapter.ts` (`vcad-kernel-wasm` B-Rep `check_clearance` + `build_receipt`).
  - Implement `faultcad verify --json` gate (`MANIFOLD`, optional `BOUNDS`, `WALL_THICKNESS`, `CLEARANCE`, `DAG_INTEGRITY`) with compact `< 250`-token JSON failure payloads and `retryBudgetRemaining` guard.
  - Add exploded-view interpolation slider, axis cutaway clipping planes, part isolation, and synced callout pins to `@faultcad/viewer`.
- **Verification Checkpoints:**
  - Unit tests pass for intentional collision fixtures (gate fails with exact `overlapAxis` and `measuredMm` delta) and corrected fixtures (gate passes with verified `irHash`).
  - `pnpm smoke:viewer` verifies explode slider (`0 -> 1`), cutaway toggle, and callout pin rendering.

### Phase 3: Fault-Propagation Graph + Finalized `.agents/skills/faultcad/` Package
- **Deliverables:**
  - Implement client-side BFS fault cascade highlighter (`useFaultStore.ts`) and `FaultInspector.tsx` side panel.
  - Implement `faultcad init-agent [claude|codex|opencode|antigravity|all]` and optional 4-tool `faultcad-mcp` stdio server (`fc_build`, `fc_verify`, `fc_manifest`, `fc_export`).
  - Author open-standard `.agents/skills/faultcad/SKILL.md` (`< 300` lines, `< 12 KB`, inline 18-line `Sculta-Pipe` primer, zero vendor-specific commands/hooks), helper scripts, and `references/`.
  - Add 2nd verified machine template (`templates/planetary-gearbox`).
- **Verification Checkpoints:**
  - Skill + optional MCP token-budget audit confirms total fixed context `< 1,500` tokens.
  - End-to-end agent test builds a new machine from plain English in `<= 2` deterministic repair turns.
  - `pnpm smoke:viewer` confirms clicking `mechanical-seal` highlights downstream cascade cleanly.

---

## 8. Explicit Non-Goals & Free-Tier Constraints

To keep FaultCAD viable on **zero-GPU laptops**, **< 512 MB RAM**, and **free-tier LLM token limits**, the following are explicitly out of scope:
1. **Zero Runtime LLM Calls:** The web viewer must work 100% offline/statically from `model.glb` + `manifest.json`.
2. **No Heavy Native CAD Stacks by Default:** No headless Blender (`bpy`), no FreeCAD, and no Python/OpenCASCADE (`n3r/AgentCAD`) in the core install path.
3. **No Photorealistic PBR / Raytracing:** No HDRI environment maps, normal/roughness texture atlases, shadow-map cascades, or GPU-heavy post-processing shaders.
4. **No Physics / FEA / CFD Simulation:** FaultCAD visualizes **structural & causal fault-propagation graphs** authored at decomposition time, not finite-element stress or fluid dynamics solvers.
5. **No Multi-User Cloud Backend:** No database, user accounts, or remote rendering servers; everything runs locally via CLI/WASM + static Vite bundle.
6. **Strict Iteration & Context Caps:** Hard cap of `< 1,500` tokens for fixed skill + MCP definitions, `< 250` tokens per verification error payload, and max `3` automatic self-correction turns before halting.

---

## Assumptions to Verify (Phase 1 Package Inspection)

Because no packages have been installed or cloned during this planning phase, the following upstream repository details—observed from public documentation and search summaries—must be verified immediately upon installing Phase 1 dependencies:

1. **`wrong-nebula/sculta` (`sculta-3d` npm package):**
   - Verify the exact npm package version, whether `sculta-3d` exposes a programmatic Node/WASM JS API or only a CLI binary (`npx sculta-3d`), and whether `sculta inspect` / `sculta lint` emit machine-readable `--json` output or structured text that `@faultcad/kernel-adapter` must parse.
   - Verify whether `sculta eval --scene` preserves per-part node names inside exported `.glb` files or merges geometry into a single mesh (if merged, `@faultcad/bridge/glb-packer.ts` will compile parts individually and assemble named nodes via `@gltf-transform/core`).
2. **`muni-works/vcad` (`vcad-kernel-wasm` / `@vcad/mcp`):**
   - Verify which crates/functions are exported on npm in `vcad-kernel-wasm` (specifically whether `check_clearance`, `dfm_check`, and `build_receipt` are callable directly from Node/TS WASM bindings or live strictly inside `@vcad/mcp` / native Rust crates).
   - Verify license terms (MIT/Apache-2.0) and WASM binary size of `vcad-kernel-wasm` before making it an optional workspace dependency.
3. **`mlightcad/awesome-cad-agent` & `n3r/AgentCAD`:**
   - Re-verify exact license and any reusable GBNF/JSON-schema conventions if referenced in `references/` during Phase 3.
