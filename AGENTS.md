# FaultCAD Agent Guidelines

FaultCAD is an open-source, agent-native system for generating verified 3D isometric machine illustrations (`model.glb` + `manifest.json`) and viewing them in a zero-LLM Three.js/R3F web app.

## Architecture & Commands

- **Blueprint:** Read `docs/ARCHITECTURE.md` for full system design.
- **Canonical CLI (all agents):**
  - `pnpm faultcad build <machine-dir> --json`
  - `pnpm faultcad manifest <machine-dir> --json`
  - `pnpm faultcad export <machine-dir> --json`
- **Workspace Build & Test:**
  - `pnpm build` — compiles `@faultcad/ir`, `@faultcad/kernel-adapter`, `@faultcad/bridge`, and `@faultcad/viewer`.
  - `pnpm test` — runs workspace unit tests.
  - `pnpm smoke:viewer` — runs headless Chromium/Playwright smoke checks against `templates/centrifugal-pump/dist`.

## Conventions

- All parts are authored in `mm` (Z-up in `.sculta` / `machine.ir.json`) and packed into `dist/model.glb` (Y-up, `mm` coordinates, `nodeName === partId`).
- Keep the viewer 100% static with zero runtime LLM calls and zero heavy PBR textures.
- Never hardcode vendor-specific slash commands, hooks, or subagents in `.agents/skills/faultcad/SKILL.md`.
