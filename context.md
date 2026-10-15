# FaultCad — Project Context

> Companion document to `README.md`. `README.md` explains **what was built and why**
> (decision tables, licensing rationale, five-day plan, demo narrative).
> This file is a **technical map**: every directory, every file, every module's
> responsibilities, the data schemas, the runtime contracts, and the current
> measured environment state.
>
> Last regenerated: 2026-10-15 · branch `main` · HEAD `e91927e`

---

## 1. Project identity

| Field | Value |
|---|---|
| Working dir | `/workspaces/FaultCad` |
| Repository name | `FaultCad` (project doc titles still say "Mech Copilot") |
| Purpose | Self-contained, offline engineering knowledgebase + read-only 3D workspace for an AI mechanical-design copilot |
| Origin | Five-day hackathon build targeting AMD infrastructure (Ollama ROCm / llama.cpp HIP-Vulkan for inference) |
| Status | Working vertical slice; **41/41 tests passing**; honest offline/CPU default |
| Runtime deps | **Python stdlib only** — no pip install required to run |
| Optional deps | `build123d>=0.13.0` (real STEP geometry), a local OpenAI-compatible LLM endpoint |
| Entry point | `python3 tools/serve.py 8765` |
| Tests | `python3 -m unittest discover -s tests` |

### Core design principles (invariant across the codebase)

1. **Reuse geometry, never generate it from a model.** build123d/OCCT do geometry; an LLM never touches it.
2. **The LLM only picks an intent.** It emits `{"intent": "<name>"}` and nothing else. It may not compute numbers.
3. **Every number carries a label.** `verified-arithmetic` · `estimate` · `solver-verified` · `unverified-proposal`.
4. **Never invent** load ratings, material strengths, torque values, or simulation results. Unknown ⇒ `null` + a citation to where it must come from.
5. **The viewer is read-only.** No gizmos, no drag, no content-editable. Enforced by tests.
6. **Offline is the default.** Regex planner works with no LLM; CAD bootstrap degrades to seed-only.

---

## 2. Directory structure

```
FaultCad/
├── README.md                      # 14.3 KB narrative doc: stack table, evidence, plan, licensing
├── PLAN.md                        # 1.4 KB current-status reconstruction + honest limitations
├── context.md                     # THIS FILE
├── .gitignore                     # var/, previews/*.bin, *.pyc, __pycache__, *.log, node_modules, .tmp
├── requirements.txt               # empty by design (stdlib-only note)
├── requirements-cad.txt           # build123d>=0.13.0
│
├── kb/                            # THE KNOWLEDGEBASE — offline, self-contained, CC0
│   ├── seed_manifest.json         # 12 bundled CAD assets + sha256 (offline seed contract)
│   ├── validation_rules.json      # 10 rules + labeling_policy (schema 0.1)
│   ├── components/                # 27 component entries + _index.json
│   ├── principles/                # 16 principle entries + _index.json (13 foundation, 3 advanced)
│   ├── assemblies/                # 4 assembly entries (graph + placements + checks)
│   ├── scenarios/                 # 3 repair-scenario entries
│   └── assets/
│       ├── cad/                   # 22 files: 12 *.step (BREP) + 10 *.stl (mesh)
│       ├── previews/              # 39 files: 27 *.glb + 12 external *.bin (gitignored)
│       └── diagrams/              # 16 *.svg principle diagrams + _readme.txt
│
├── tools/                         # Python backend + generators (stdlib only)
│   ├── serve.py                   # 337 L  HTTP server: UI + JSON API + asset serving
│   ├── kb_agent.py                # 301 L  retrieval, calculators, validation, CLI
│   ├── copilot.py                 # 176 L  interview slots, configure/diff, image ingest
│   ├── sim.py                     # 150 L  four-bar kinematics + lumped thermal estimates
│   ├── cadlib.py                  # 339 L  CAD bootstrap, sha256 cache, STEP validation, GLB writer
│   ├── gen_kb.py                  # 313 L  generator: components + STEP/STL/GLB (needs build123d)
│   ├── gen_principles.py          # 451 L  generator: principles + SVG diagrams (stdlib only)
│   └── gen_assemblies.py          # 216 L  generator: assemblies, scenarios, rules
│
├── web/                           # 2.5D/3D frontend, no build step
│   ├── index.html                 # 85 L   single-page shell, importmap, inline CSS
│   ├── app.js                     # 357 L  three.js scene, inspector, prompt, diff rendering
│   └── vendor/three/              # vendored r160 (offline; no CDN)
│       ├── build/three.module.js
│       └── examples/jsm/{controls/OrbitControls.js, loaders/GLTFLoader.js, utils/BufferGeometryUtils.js}
│
├── tests/                         # 8 unittest files, 41 tests
│   ├── test_api.py                # HTTP endpoints, traversal guard, agent regression
│   ├── test_workflow.py           # engine-bay workflow, diff, before/after, labels
│   ├── test_integrity.py          # KB referential integrity, preview assets exist
│   ├── test_cadlib.py             # STEP validation, offline mode, GLB magic, seed state
│   ├── test_calc.py               # calculator correctness
│   ├── test_sim.py                # four-bar + thermal
│   ├── test_frontend.py           # node --check, no-edit-controls, DOM id wiring
│   └── test_viewer_readonly.py    # read-only invariant across all web assets
│
├── research/
│   └── SOURCES.txt                # 98 numbered external references used for the stack decisions
│
└── var/                           # RUNTIME ONLY — gitignored, never authoritative
    ├── cache/
    │   ├── index.json             # 9 cached FreeCAD-library parts, pinned commit
    │   ├── tree.json              # 3.7 MB GitHub tree snapshot (11,125 blobs)
    │   ├── rejects.jsonl          # 41 rejected fetches with reasons
    │   └── cad/objects/           # 9 content-addressed .step files (git blob sha name)
    └── uploads/                   # image uploads (sha256 filename)
```

**Size on disk:** `kb` 5.1 MB · `var` 4.2 MB · `web` 1.5 MB · `tools` 244 KB · `tests` 96 KB · total repo ≈ 15 MB.
**Tracked files:** 160.

---

## 3. Files summary (what each file does)

### 3.1 Root documentation

| File | Purpose |
|---|---|
| `README.md` | Primary doc. Verified-evidence table, decision table (layer/choice/license/why/AMD relevance), folder structure, JSON schemas, 5 example entries, AI workflow, 2.5D interface coverage matrix, five-day plan, licensing summary, 7 honest risks, MVP capability list, run instructions. |
| `PLAN.md` | Short current-status reconstruction. Notes the original plan lives at `/home/codespace/.opencode/plan/PLAN.md`, baseline commit `d64fdb6`, and lists 4 honest limitations. |
| `context.md` | This technical map. |
| `requirements.txt` | Comment-only: core backend has no third-party deps. |
| `requirements-cad.txt` | Single line: `build123d>=0.13.0`. |

### 3.2 `tools/` — backend modules

#### `tools/serve.py` (337 lines) — HTTP server
Stdlib `ThreadingHTTPServer` + `BaseHTTPRequestHandler`. Starts `cadlib.start_background(max_parts=10)` at import.

- **Intents table** (module-level `INTENTS`, 4 entries): `slow_down_gear_train`, `fourbar_check`, `valve_leak`, `engine_bay_design`. Each has a regex `pattern`, target `assembly`, canned `answer`, optional `changes`, `citations`, `open_items`.
- **`llm_tool_call(prompt)`** — optional; POSTs to `LLM_URL` with `max_tokens=60, temperature=0`, regex-extracts `{"intent": name}`. Returns `None` on any failure.
- **`agent_reply(prompt)`** — LLM first, then regex fallback (counts regex matches per intent, picks highest), then KB-search-only answer. Returns `api_version`, `label`, `answer`, `changes`, `assembly`, `validation`, `citations`, `open_items`, `planner` (`llm` | `regex-fallback`).
- **`device_probe()`** — checks `/dev/kfd`, `/dev/dri`, `rocm-smi`. **Never claims GPU unless `/dev/kfd` exists.**
- **`llm_probe()` / `system_info()`** — honest backend/device/CAD status for `/api/system`.
- **`_path_safe(rel)`** — `realpath` containment check; traversal ⇒ 403.
- **Body limit** 25 MB on JSON POST.

**Routes:**

| Method | Path | Behaviour |
|---|---|---|
| GET | `/`, `/index.html` | serve `web/index.html` |
| GET | `/favicon.ico` | 204 no-op |
| GET | `/web/*` | static web assets, realpath-guarded (403 on escape) |
| GET | `/api/kb` | counts + flattened entry list (all 4 pools) |
| GET | `/api/entry?id=` | `{entry, preview}` where preview is `/kb-assets/...glb` or `...svg` |
| GET | `/api/assembly?id=` | assembly JSON, 404 `UNKNOWN_ASSEMBLY` if not type=assembly |
| GET | `/api/system` | backend, device, model, llm_status, `cad.cad_state()`, device_probe |
| GET | `/api/interview?assembly=` | up to 5 grounded slots |
| GET | `/kb-assets/*` | glb/bin/svg/stl/step/json with correct MIME; realpath-guarded |
| POST | `/api/agent` | `{prompt}` ≤500 chars → labeled agent reply |
| POST | `/api/upload` | `{filename, data_base64}` → sha256-stored image; rejects non-image ext / bad base64 / >5 MB |
| POST | `/api/configure` | `{assembly, answers}` → validate answers then produce diff + checks + proposed placements |
| POST | `/api/sim` | 3 thermal scenarios × assembly + component allocations + four-bar sweep + min transmission angle + rpm factor |

Error envelope: `{"api_version":"1","error":{"code","message","detail"}}` with codes `MISSING_ID`, `UNKNOWN_ID`, `UNKNOWN_ASSEMBLY`, `BAD_JSON`, `BAD_UPLOAD`, `BAD_ANSWERS`, `INVALID_ANSWERS`, `NOT_FOUND`, `FORBIDDEN`.

#### `tools/kb_agent.py` (301 lines) — the agent's brain
- **Lazy loader** `_lazy()` / `_load_dir()` reads `kb/{components,assemblies,principles,scenarios}` (skipping `_`-prefixed) + `validation_rules.json` into `_COMPONENTS/_ASSEMBLIES/_PRINCIPLES/_SCENARIOS/_RULES`.
- **Retrieval** `_score()` — token-overlap "BM25-lite": stopword-filtered lowercase alnum tokens, count hits in the JSON dump +2 bonus for `id`/`label`/`title`/`summary`/`symptom`/`simple`, halved. `kb_search(query, kind=None, limit=8)` returns `{score, kind, id, label, summary}` sorted desc.
- **Calculators** (all return `{value, label, formula, refs}`):

| Name | Formula | Label |
|---|---|---|
| `centre_distance` | `C = m(z1+z2)/2` | verified-arithmetic |
| `gear_ratio` | `i = z2/z1` | verified-arithmetic |
| `belt_length` | `L = 2C + π/2(d1+d2) + (d2−d1)²/(4C)` | **estimate** |
| `shaft_torsion` | `τ = 16T/(πd³)` | verified-arithmetic (+ note: compare to yield with human-chosen SF) |
| `tolerance_stack` | `WC = Σ\|ti\|`, `RSS = √Σti²` | verified-arithmetic |
| `dof` | `DOF = 3(n−1) − 2j1 − j2` | verified-arithmetic |
| `grashof` | `s + l ≤ p + q` | verified-arithmetic (+ note: false ⇒ double-rocker) |

- **`validate_assembly(id, overrides)`** — applies virtual overrides (per-part dict or assembly-level) then runs hard-coded check sets per assembly. Result: `{assembly, overrides, results[], all_pass, has_open_items}`. `pass` is tri-state: `True` / `False` / `None`(open). Falls back to `copilot.configure` for `ASM-ENGINE-BAY-01`, and to an `UNKNOWN-ASSEMBLY` open item otherwise.
- **`propose_change(id, overrides)`** — label logic: `verified-arithmetic` (all pass, no opens) · `verified-with-open-items` (all pass, some opens) · `blocked-by-rules`.
- **`preview_paths(id)`** — glb/step/stl for components, svg for principles, note+parts for assemblies.
- **`demo()`** — 7-step vertical slice: search → get params → baseline validation → proposal A (fails R-GEAR-CENTRE) → proposal B (passes) → ratio recompute → citation + human-owned open items.
- **CLI**: `search`, `get`, `validate`, `calc`, `demo`, `stats`, `propose`.

#### `tools/copilot.py` (176 lines) — session/interview/configure
- **`import_image(payload)`** — extension allowlist (png/jpg/jpeg/webp/gif/bmp), `base64` validate, 5 MB cap, sha256 filename, stored in `var/uploads`. Returns `"scale unknown unless a reference dimension is supplied"`.
- **`scale_from_reference(points_px, known_mm)`** — mm-per-pixel from 2 pixel points; `None` on bad input.
- **`interview_slots(assembly_id)`** — 5 slots for `ASM-ENGINE-BAY-01`, each with `name/unit/type/why/range/default`: `required_power_kw` (5–500, def 60), `budget_band` (enum budget/standard/premium, def budget), `cooling_mode` (enum sea water/fresh water/closed loop, def sea water), `shaft_angle_deg` (0–20, def 8), `ambient_water_temp_c` (−5–40, def 25).
- **`validate_answers()`** — unknown slot / non-number / out-of-range / invalid-option errors.
- **`configure(assembly_id, answers)`** — the rule engine:
  - closed loop + budget ⇒ **refuses** strainer→heat-exchanger swap, emits `R-CAPACITY-BUDGET` fail + alternative.
  - closed loop + ≥standard ⇒ removes `sea-water-strainer-50mm`, adds `closed-loop-heat-exchanger`; `R-CAPACITY` stays OPEN (datasheet needed).
  - power > 75 kW ⇒ 50 mm strainer insufficient: budget ⇒ **refuse**; ≥standard ⇒ swap to `sea-water-strainer-75mm`.
  - `fresh water` ⇒ modifies strainer `fluid` sea water → fresh water.
  - angle > 10° ⇒ swap `thrust-bearing-100mm` → `thrust-bearing-120mm`; `CHK-ALIGNMENT` pass iff ≤12°.
  - `CHK-COOLING` and `CHK-VIBRATION` are always **OPEN** (need solver/datasheet).
  - Builds `proposed_placements` by moving removed→added placement keys so the viewer renders a true before/after.
  - Returns `{assembly, answers, label, checks, diff{added,removed,modified}, proposed_placements, accepted_swaps, refused_swaps}`.

#### `tools/sim.py` (150 lines) — deterministic physics (no LLM, no disk reads)
- **`fourbar_positions(ground, crank, coupler, rocker, θ)`** — exact loop closure via law of cosines; `None` when `d` is outside `[|lc−lr|, lc+lr]`.
- **`_transmission_angle(...)`** — angle between coupler and rocker vectors, folded to ≤90°.
- **`fourbar_min_transmission_angle(..., n=360)`** — `(min, valid_count, total)`.
- **`gear_ratio`**, **`shaft_power_loss_kw(power, η)`**.
- **`THERMAL_SCENARIOS`** — nominal (25 °C, load 1.0, h=200, η_mesh 0.96) · best (20 °C, 0.8, h=350, 0.97) · adverse (40 °C, 1.0, h=100, 0.94).
- **`thermal_engine_bay(...)`** — lumped-capacitance steady state: `ΔT = P_loss/(h·A)`, `τ = m·cp/(h·A)`. Status thresholds: ≥100 critical, ≥85 warning, else acceptable. **Always `label: "estimate"`**, includes `assumptions`, `warnings`, `refs: [PR-THM-01, PR-MAT-01]`.
- **`thermal_components(...)`** — allocates heat by declared share weights. Engine bay: engine-block 0.62, gearbox 0.18, shaft 0.12, thrust-bearing 0.08. Gear train: bearing 0.50, shaft 0.20, each gear 0.15. Weights are returned so the heuristic is visible.
- **`kinematics_engine_bay(angle, ratio)`** — `propeller_rpm_factor = 1/ratio`.

#### `tools/cadlib.py` (339 lines) — CAD bootstrap + cache
- Paths: `var/cache/{index.json,tree.json,rejects.jsonl,cad/objects/}`; source repo `FreeCAD/FreeCAD-library`, commit pinned at runtime.
- **`validate_step(path)`** — pure Python: existence, ≥64 bytes, `ISO-10303-21` magic, `HEADER;`/`DATA;`/`≥2×ENDSEC;`, unit sniff (`mm` vs non-mm), optional build123d import for real bbox/volume with sanity bounds (`SIZE_OR_VOLUME_BAD`), traversal check. Returns `(ok, reason, meta)`; reasons: `NO_FILE`, `EMPTY`, `UNREADABLE`, `NOT_STEP`, `MALFORMED_STEP`, `SIZE_OR_VOLUME_BAD`, `PATH_TRAVERSAL`.
- **`write_glb_box(path, x, y, z, rgb)`** — hand-rolled minimal glTF 2.0 binary GLB box (single buffer, POSITION + indices, PBR material). Magic `glTF`. Used for proxy previews.
- **`fetch_tree()`** — cached; `MECHCOPILOT_OFFLINE=1` ⇒ `{commit: None, error: "offline mode"}`; else GitHub API default-branch → commit → recursive tree (pinned, never a moving ref).
- **`bootstrap(max_parts=12)`** — filters `Mechanical Parts/` + category segments (Bearings, Pulleys, Coupling, Mountings, Fasteners, Wheels, Profiles, Enclosures), sorts by path, content-addressed by git blob sha, downloads via `raw.githubusercontent.com/<repo>/<commit>/<path>`, validates, records sha256 + CC-BY-3.0 attribution flags. **Never raises** — failures go to `rejects.jsonl`.
- **`start_background(max_parts)`** — daemon thread, guarded against double-start.
- **`index_state()` / `cad_state()`** — object count, reject count, seed part count, `seed_missing`, cached parts, commit, `offline_mode`. `source_state` is `seed-only` or `seed-plus-cache`.

#### Generators (regenerate the KB; not needed at runtime)
- **`tools/gen_kb.py`** (313 L) — build123d required. `gear_body()`, shafts, flanges, valve, bearings. Per part: `export_step` + `export_stl(tolerance=0.1)` + `export_gltf` → `asset{}`, `geometry{bbox_mm, volume_mm3}`, `parameters`. Reuses `bearing-608zz.step` and `gt2-pulley-16t.step` (CC-BY-3.0). Writes `components/*.json` + `_index.json`.
- **`tools/gen_principles.py`** (451 L) — stdlib only. Builds 16 principle JSONs and 16 hand-authored SVGs using helpers `svg_wrap()`, `arrow()`, `circle_joint()`. Writes `_index.json` splitting foundation/advanced.
- **`tools/gen_assemblies.py`** (216 L) — stdlib only. Emits 3 assemblies, 3 scenarios, and `validation_rules.json` (10 rules + `labeling_policy`). Note: `ASM-ENGINE-BAY-01` is **not** produced by this script; it is hand-authored.

### 3.3 `web/` — frontend

#### `web/index.html` (85 lines)
Single page, no build step. CSS variables (`--bg #0b0f17`, `--acc #7fd4ff`, `--warn #ffd166`, `--bad #ff6b6b`). 3-column grid `220px | 1fr | 390px`: KB list · stage (canvas + overlay + hoverinfo + labelbar + legend) · inspector + AI prompt panel.
Buttons: `send`, `demobtn`, `play`, `pause`, `reset`, `showOriginal`, `showProposed`, `thermalNom/Best/Adv`; file input `imgfile`.
Importmap maps `three` and `three/addons/` to **local vendored** paths — no CDN.

#### `web/app.js` (357 lines)
- Scene: `WebGLRenderer` (antialias), `PerspectiveCamera(45)`, `OrbitControls`, ambient + directional light, `GridHelper(1200,60)`.
- **`partAt(obj)`** — walks up looking for `userData.id`. Comment is explicit: never read `Object3D.id` (three.js internal numeric handle shadows it).
- **`componentMap`** — eagerly fetched at boot via `loadComponents()` (`/api/kb` then `/api/entry` per component).
- **`glbTemplates`** — cache of loaded `THREE.Object3D` templates per component; `null` when load fails.
- **`partGeometry(part, entry, state)`** — real GLB when available (clones materials, clamps `metalness ≤ 0.25` because glTF defaults to metallic 1.0 and renders black without an env map), else a bbox-sized labelled proxy box.
- **`renderAssembly(asmId, diff, placementsOverride)`** — iterates `placements` (array or object), maps KB `(x, y, z)` to three.js `(x, z, y)`, draws `graph.edges` as lines, and draws **ghosted removed parts** (opacity 0.28) from the original placement graph. Calls `frameScene()` to auto-fit the camera.
- **`inspect(id)`** — HTML-escaped inspector with bbox, provenance source/license, parameters.
- **Diff colors** — added `0x4ade80` green, removed `0xef4444` red, modified `0xf59e0b` amber, base `0x7fd4ff`, proxy `0x94a3b8`.
- **Animation** — `play`/`pause`/`reset`; propeller/shaft/gear/pulley spin on Z and Y, link/lever/coupler oscillate on Z.
- **Thermal** — `runThermal(scenario)` recolors parts on a 20→120 °C blue→green→red ramp and writes a legend + labeled reply block.
- **`configureAndShow(asmId, answers)`** — no answers ⇒ fetch `/api/interview` and render the 5-slot form; with answers ⇒ POST `/api/configure`, store `lastDiff` / `lastProposedPlacements`, re-render, append diff/accepted/refused summary.
- **`uploadImage()`** — FileReader → base64 → POST `/api/upload`, shows sha256 + size + the scale caveat.

#### `web/vendor/three/`
Vendored three.js r160: `build/three.module.js`, `examples/jsm/controls/OrbitControls.js`, `examples/jsm/loaders/GLTFLoader.js`, `examples/jsm/utils/BufferGeometryUtils.js`. Vendoring is what makes the demo truly offline (README risk #5 is therefore resolved).

### 3.4 `tests/` — 41 tests, all passing

| File | Covers |
|---|---|
| `test_api.py` (60 L) | `/api/kb`, traversal 403/404 on `/kb-assets/../web/index.html` and `/web/../.git/HEAD`, gear-train label regression == `verified-with-open-items`, `/api/configure` diff + refusal, `/api/sim` scenarios + component map, `/api/system` cad/backend keys, `/api/upload` 400 on `.txt`. Binds 127.0.0.1:8797. |
| `test_workflow.py` (77 L) | Engine bay has 9 placements and ≥5 edges; all graph parts exist as components; diff + before/after; refused swap at 90 kW budget closed-loop; thermal labels/warnings; live HTTP flow on :8796; 50→75 mm strainer accepted swap and its placement move; gear proposal label; `all_pass` and `has_open_items` true; interview defaults must pass validation; read-only string ban. |
| `test_integrity.py` (38 L) | No assembly graph references a missing component; every component has `id` + `provenance`; declared `preview_glb` files exist on disk; `configure` only adds real components; `pulley-gt2-16t` must not mate with the nonexistent `belt-gt2`. |
| `test_cadlib.py` (45 L) | Real `bearing-608zz.step` validates with `units == mm`; garbage `.step` ⇒ `NOT_STEP`; traversal path rejected; `write_glb_box` emits `glTF` magic; `cad_state()` seed parts ≥1 and none missing; offline mode yields `commit is None`. |
| `test_calc.py` (16 L) | Centre distance 48.0 for 18/30/m2; Grashof false for 150/60/120/80; stack WC 0.2 for [0.1,0.05,0.05]; planar DOF == 1 for (4 links, 4 joints). |
| `test_sim.py` (15 L) | Min transmission angle exists and ≥70 % of samples valid; adverse thermal status threshold + warning passthrough + `label == "estimate"`; `kinematics_engine_bay(0, 2.0)` ≈ 0.5. |
| `test_frontend.py` (26 L) | `node --check web/app.js` (skips if no node); bans `TransformControls`/`DragControls`/`onPointerDrag`/`contenteditable`; vendored `three.module.js` present; every `getElementById` target defined in HTML or JS. |
| `test_viewer_readonly.py` (16 L) | Walks all `web/**/*.html|js|css` and asserts no gizmo strings. |

### 3.5 `kb/` — knowledgebase contents

#### Components (27 entries, `_index.json` included)
| Category | IDs |
|---|---|
| gears | `spur-gear-18t-m2`, `spur-gear-30t-m2` |
| bearings | `bearing-608zz`*, `housing-plate`, `thrust-bearing-100mm`, `thrust-bearing-120mm` |
| shafts | `shaft-6mm`, `propeller-shaft-proxy` |
| drives | `pulley-gt2-16t`*, `coupling-100mm`, `marine-gearbox-proxy`, `propeller-proxy` |
| linkages | `lever-arm-80`, `coupler-link-120`, `ground-link-150` |
| fasteners | `pin-6mm`, `bolt-M6x40` |
| springs | `spring-stub` |
| piping | `pipe-flange-dn25`, `valve-body-dn25`, `gasket-dn25` |
| cooling | `sea-water-strainer-50mm`, `sea-water-strainer-75mm`, `closed-loop-heat-exchanger` |
| exhaust | `exhaust-riser-dn50` |
| structure | `silent-mount-400` |
| engines | `engine-block-proxy` |

`*` = reused geometry, **CC-BY-3.0**, FreeCAD/FreeCAD-library (`Mechanical Parts/Bearings/608ZZ`, `Mechanical Parts/Pulleys/GT2_16T`), attribution required.
All others: **CC0-1.0**, either "authored for this KB (build123d)" or "authored parametric conceptual proxy (no real part)".

**Component schema:** `id, type, category, label, summary, parameters{name:{value,unit,range|note,verified}}, geometry{bbox_mm,volume_mm3}, asset{step,stl,preview_glb}, interfaces[{kind,spec}], connections{accepts,mates_with,joint}, governing{principles,equations}, checks[], provenance{source,license,url,note}`.

#### Principles (16 entries)
Foundation (13): `PR-FBD-01` force/torque/FBD · `PR-DOF-01` degrees of freedom · `PR-LVR-01` levers · `PR-GTR-01` gears/ratios/centre distance · `PR-BLT-01` belt & pulley · `PR-SFT-01` shafts torsion/bending · `PR-BRG-01` bearings · `PR-FST-01` fasteners & preload · `PR-SPR-01` springs · `PR-MAT-01` materials · `PR-FRI-01` friction/lubrication/wear · `PR-TOL-01` tolerances/stack-up · `PR-ASM-01` assembly order.
Advanced (3): `PR-4BAR-01` four-bar · `PR-THM-01` thermal expansion · `PR-FAT-01` fatigue & safety factor.

**Principle schema:** `id, level, category, title, simple, equations[], variables, visual(svg path), failure_modes[], example, agent_use, limits, verify_with, schema, type, license, provenance`.
Each has a matching `kb/assets/diagrams/PR-*.svg`.

#### Assemblies (4 entries)
| ID | Label | Notes |
|---|---|---|
| `ASM-ENGINE-BAY-01` | Yacht engine installation (conceptual) | Hand-authored. 9 placements (12 instances — 4× `silent-mount-400`), 9 graph parts, 6 edges, 9-step install order. Checks: CHK-COOLING, CHK-ALIGNMENT, CHK-CLEARANCE, CHK-VIBRATION. This is the default assembly in the viewer. |
| `ASM-GEARTRAIN-01` | Parallel-shaft gear train (18T → 30T) | 18T→30T, centre distance 48 mm, ratio 1.667, efficiency `null` (range 0.94–0.97, not measured). Install: housing→bearing→shaft→gears. Checks: CHK-CENTRE-DIST, CHK-MODULE-MATCH, CHK-BEARING-COUNT, CHK-TORQUE-RATING (open). |
| `ASM-FOURBAR-01` | Crank-rocker four-bar linkage | ground 150 / crank 60 / coupler 120 / rocker 80 — **non-Grashof** (210 > 200), so it is a double-rocker; ground the shortest link for full rotation. |
| `ASM-PIPEVALVE-01` | Pipe-and-valve demo (DN25 flanged) | 16 × M6×40, 2 gaskets. Explicitly **NOT** EN 1092 / ASME B16.5 traceable. |

#### Scenarios (3 entries)
`SC-GEAR-NOISE-01` (grinding under load) · `SC-LINKAGE-BIND-01` (mid-stroke bind) · `SC-VALVE-LEAK-01` (flange weep).
**Scenario schema:** `id, assembly, symptom, probable_causes[{cause, evidence_to_collect, kb_refs}], procedures[], verification, safety_notes, kb_refs[], provenance`.
Each cause carries explicit evidence-to-collect; each scenario ends with a verification step and a safety note. `SC-VALVE-LEAK-01` step 5 states the agent must not invent torque values.
Note: scenarios reference `PR-LUB-01` in a couple of `kb_refs`, which does not exist as an entry (friction is `PR-FRI-01`) — a known loose end, not caught by tests.

#### Validation rules (10)
`R-GEAR-MODULE` · `R-GEAR-CENTRE` (|C − m(za+zb)/2| ≤ 0.05 mm) · `R-BORE-FIT` · `R-GRASHOF` · `R-DOF` · `R-GASKET` · `R-MATERIAL-KNOWN` (refuse strength numbers) · `R-SPRING-RATE` (keep null) · `R-LOAD-CLAIMS` · `R-ASSEMBLY-ORDER`.
Each: `{id, applies_to, check, on_fail, refs[]}`.

**Labeling policy** (verbatim keys): `verified-arithmetic` (exact algebra/geometry, formula shown) · `estimate` (closed-form approximation with stated assumptions) · `solver-verified` (CalculiX/PyNite with retained job files) · `unverified-proposal` (everything else; must be labeled in UI) · `never-do` (invent load ratings, material strengths, torque values, simulation results).

#### Assets
- `kb/assets/cad/` — 12 STEP + 10 STL. Real BREP for authored parts (spur gears ~94/150 KB, flanges, valve, housing, links, pins, shafts, spring), reused bearing and GT2 pulley STEP.
- `kb/assets/previews/` — 27 GLB (authored GLBs for build123d parts, `write_glb_box` proxies for conceptual parts) + 12 external `.bin` companions (gitignored but served by the backend; the `.glb`/`.bin` pair must stay together).
- `kb/assets/diagrams/` — 16 SVGs, CC0, generated by `gen_principles.py`.
- `kb/seed_manifest.json` — schema 1, `count: 12`, 12 assets with sha256 + `"source": "bundled"`. Drives the offline seed accounting in `cadlib.cad_state()`.

### 3.6 `var/` — runtime state (gitignored)
- `var/cache/index.json` — 9 cached FreeCAD-library entries pinned at commit `f5ca01cdcaa2f69b9295a6382719c2d90628780c`.
- `var/cache/tree.json` — 3.7 MB GitHub recursive tree (11,125 blobs) so offline restarts skip the network.
- `var/cache/rejects.jsonl` — 41 rejected fetches, each with `{name, reason, path, when}`. Nothing is dropped silently.
- `var/cache/cad/objects/` — 9 content-addressed `.step` files named by git blob sha.
- `var/uploads/` — sha256-named uploaded images.

---

## 4. Runtime flows

### 4.1 Boot
```
python3 tools/serve.py 8765
  → serve.py imports kb_agent, cadlib, copilot, sim
  → cadlib.start_background(max_parts=10)   # daemon, never blocks startup
  → ThreadingHTTPServer on 127.0.0.1:8765
```
Browser opens `/` → `app.js` boots → `/api/kb` → `/api/entry` per component → `renderAssembly('ASM-ENGINE-BAY-01', null)`.

### 4.2 Prompt → labeled reply
```
prompt
  → agent_reply()
      → llm_tool_call()?        (optional; {"intent": name}, temp 0, 60 tokens)
      → regex intent match?    (default, offline)
      → kb_search() fallback?  (retrieval-only, label unverified-proposal)
  → kb_agent.propose_change(assembly, changes)
      → validate_assembly()  → checks[] with tri-state pass
      → label: verified-arithmetic | verified-with-open-items | blocked-by-rules
  → response {label, answer, changes, validation, citations, open_items, planner}
  → frontend: if response has an assembly → configureAndShow() → interview form → /api/configure → diff render
```

### 4.3 Before/after diff
```
/api/configure {assembly, answers}
  → copilot.validate_answers()          (type + range + enum)
  → copilot.configure()
      → rules decide added / removed / modified / accepted / refused
      → proposed_placements = placements with removed keys renamed to added keys
  → renderAssembly(asm, diff, proposed_placements)
      → added green · removed red (plus 0.28-opacity ghosts from original) · modified amber
  → Original / Proposed buttons re-render either side at any time
```

### 4.4 Environment variables

| Variable | Effect |
|---|---|
| `MECHCOPILOT_OFFLINE=1` | Skip all network CAD sync; `fetch_tree()` returns `commit: None`; run from `kb/assets/cad` seed only |
| `LLM_URL` | OpenAI-compatible chat-completions endpoint (Ollama / llama.cpp). Unset ⇒ offline regex planner |
| `LLM_MODEL` | Model name; defaults to `local` |

---

## 5. Measured environment state (this machine, 2026-10-15)

| Item | Value |
|---|---|
| OS | Linux 6.8.0-1064-azure, Ubuntu 22.04, x86_64 |
| Python | 3.14.2 (stdlib-only backend) |
| Node | present (`/home/codespace/nvm/current/bin/node`) — enables the `node --check` test |
| `/dev/kfd` | **absent** → `has_kfd: false` → device reported as `cpu` |
| `rocm-smi` | **not installed** → `rocm_smi: false` |
| build123d | not installed in the active interpreter (optional path only) |
| Tests | `Ran 41 tests ... OK` in ~1.6 s |

**Conclusion:** no AMD GPU acceleration is detected or claimed. The deterministic CPU/offline path is the primary and only verified path. GPU support exists as an optional, honest-probed code path (`device_probe` → `system_info` → `/api/system`), not as a claim.

---

## 6. Data schemas quick reference

```
component:  id, type, category, label, summary, parameters{}, geometry{bbox_mm,volume_mm3},
            asset{step,stl,preview_glb}, interfaces[], connections{accepts,mates_with,joint},
            governing{principles,equations}, checks[], provenance{source,license,url,note}

assembly:   id, type, label, category, summary, parameters{},
            graph{parts[{part,quantity,role,note}], edges[{from,rel,to,interface,requires}],
                  install_order[], disassembly_blockers[]},
            checks[{id,rule,status}], view{layered_diagram,animation},
            repair_scenarios[], provenance{}, placements{part → {pos[x,y,z], rot[]} | [{...}]}

principle:  id, level, category, title, simple, equations[], variables, visual(svg),
            failure_modes[], example, agent_use, limits, verify_with, schema, type, license, provenance

scenario:   id, assembly, symptom, probable_causes[{cause,evidence_to_collect,kb_refs}],
            procedures[], verification, safety_notes, kb_refs[], provenance

check:      {check|id|rule, pass: true|false|null, label, detail, refs[]}
label:      verified-arithmetic | estimate | solver-verified | unverified-proposal | verified-with-open-items | blocked-by-rules
```

Coordinate convention: KB placements are `(x, y, z)` mechanical; `app.js` renders as three.js `(x, z, y)`.

---

## 7. Licensing summary

| Asset class | License |
|---|---|
| KB metadata, principle text, SVG diagrams, authored geometry, all code in `tools/`, `tests/`, `web/` | **CC0-1.0 / MIT-style (ours)** |
| `bearing-608zz.step`, `pulley-gt2-16t.step` (and cached FreeCAD-library objects) | **CC-BY-3.0** — attribution required, recorded in `provenance` and in `var/cache/index.json` |
| build123d + OCP | Apache-2.0 |
| three.js r160 (vendored) | MIT |
| CalculiX / OpenSCAD / FCGear / FreeCAD | GPL/LGPL — invoked as **separate processes only, never linked**, so copyleft does not reach this repo |
| LLM runtimes (Ollama, llama.cpp) | MIT |

**Explicitly avoided:** Khan Academy (CC-BY-NC-SA, non-commercial), PhET app code (GPL-3.0), 507movements.com images (mirroring not requested; use the 1868/1908 public-domain scans on Internet Archive / Wikimedia instead — see refs [74], [75], [50], [73] in `research/SOURCES.txt`).

---

## 8. Honest limitations (carried in README, PLAN.md, and code comments)

1. **Tooth geometry is simplified** — cylindrical bumps, not involutes. Fine for ratio/centre-distance reasoning; use FCGear before printing.
2. **Valve/flange geometry is demo-only** — not EN 1092 or ASME B16.5 traceable; no PN claims.
3. **No simulation in the demo path** — `CHK-TORQUE-RATING` and `CHK-TRANSMISSION-ANGLE` stay OPEN by design.
4. **Thermal output is lumped-capacitance estimation**, not CFD/FEM; heat-share weights are a stated heuristic, returned in the response.
5. **Datasheet numbers are deliberately absent** (bearing C, torque tables, spring rates) — entries say where they must come from.
6. **Conceptual proxies are never presented as manufacturer models.**
7. **AMD acceleration is unverified here**; GPU is inference-only in this MVP. Future GPU work: rocALUTION / hipSPARSE for sparse solves (CalculiX's only GPU path is CUDA via PaStiX).
8. `.glb` previews may be glTF-JSON + external `.bin`; any fix must keep the pair together (`.bin` is gitignored, so a fresh clone depends on the seed/rebuild path).
9. Cosmetic: `cadlib.write_glb_box` writes the file twice (second write is the correct one); `showSingle()` in `app.js` is an intentional no-op stub.

---

## 9. Common commands

```bash
# run the workspace (stdlib only)
python3 tools/serve.py 8765            # http://127.0.0.1:8765

# tests
python3 -m unittest discover -s tests  # 41 tests

# agent CLI
python3 tools/kb_agent.py stats
python3 tools/kb_agent.py search "gear noise"
python3 tools/kb_agent.py get ASM-GEARTRAIN-01
python3 tools/kb_agent.py validate ASM-GEARTRAIN-01
python3 tools/kb_agent.py calc centre_distance '{"z1":18,"z2":45,"module":2}'
python3 tools/kb_agent.py calc tolerance_stack '{"tolerances":[0.1,0.05,0.05]}'
python3 tools/kb_agent.py propose ASM-GEARTRAIN-01 '{"spur-gear-30t-m2":{"teeth":45},"centre_distance_mm":63.0}'
python3 tools/kb_agent.py demo

# regenerate KB (gen_kb.py needs: pip install -r requirements-cad.txt)
python3 tools/gen_principles.py     # stdlib only
python3 tools/gen_assemblies.py     # stdlib only

# optional local AMD LLM (chooses intents only, never computes)
ollama serve                        # ROCm build
LLM_URL=http://127.0.0.1:8080/v1/chat/completions LLM_MODEL=qwen2.5:7b python3 tools/serve.py 8765

# fully offline
MECHCOPILOT_OFFLINE=1 python3 tools/serve.py 8765
```

---

## 10. Where to make changes

| Goal | Touch |
|---|---|
| Add a component | `kb/components/<id>.json` (+ `_index.json`), optionally generate via `tools/gen_kb.py` |
| Add a principle | `kb/principles/PR-*.json` + `kb/assets/diagrams/PR-*.svg`, update `kb/principles/_index.json` |
| Add/change an assembly | `kb/assemblies/*.json`; add a check branch in `tools/kb_agent.py::validate_assembly` |
| Add a validation rule | `kb/validation_rules.json` (+ `gen_assemblies.py` if it should survive regeneration) |
| Add a calculator | `tools/kb_agent.py` (`calc_*` + `CALCS` dict) |
| Add an agent intent | `tools/serve.py::INTENTS` (regex, assembly, answer, changes, citations, open_items) |
| Add an interview slot | `tools/copilot.py::interview_slots` + its branch in `configure()` |
| Add an API route | `tools/serve.py` `do_GET` / `do_POST` + a test in `tests/test_api.py` |
| Change the scene | `tools/serve.py` `_ASSEMBLIES` placements + `web/app.js` `renderAssembly` |
| Change read-only enforcement | tests in `tests/test_viewer_readonly.py` and `tests/test_frontend.py` |

**Invariants a change must not break** (all test-enforced): no assembly part may reference a missing component; every declared `preview_glb` must exist on disk; `configure()` may only add real component IDs; built-in interview defaults must pass `validate_answers`; no `TransformControls` / `DragControls` / `contenteditable` anywhere in `web/`; no path traversal through `/web/*` or `/kb-assets/*`; gear-train proposal must remain `verified-with-open-items`; engine-bay must have 9 placements.