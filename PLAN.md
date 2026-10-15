# PLAN.md — AMD Mechanical Engineering Copilot (reconstructed current status)

Original recovered plan is at `/home/codespace/.opencode/plan/PLAN.md`.
Commit baseline: `d64fdb6`; current work continues from that commit.

## Current implementation status

- Core KB, retrieval, validation, labeling policy preserved.
- CAD cache/bootstrap: `tools/cadlib.py`, `kb/seed_manifest.json`, `var/cache` runtime only.
- Conceptual engine-bay assembly: `kb/assemblies/ASM-ENGINE-BAY-01.json`.
- Deterministic simulation: `tools/sim.py`.
- Copilot workflow/interview/image ingest: `tools/copilot.py`.
- Read-only viewer shell + multi-box assembly scene: `web/index.html`, `web/app.js`.
- Vendored Three.js r160 in `web/vendor/three/`.
- honest `/api/system` backend/device/CAD status.
- Standard-library tests: 38 passing (`python3 -m unittest discover -s tests`).
- Headless-Chromium smoke test of the real page (scene render, demo flow, thermal legend, hover inspector) performed with zero console/page errors.

## Honest limitations

- Authentic high-detail CAD geometry optional only if vendored build123d install.
- Thermal values are lumped-capacitance estimates, not CFD/FEM or validated engineering analysis.
- AMD acceleration remains unverified in this environment; deterministic CPU/offline path is primary.
- Engine parts are conceptual proxies and are never presented as manufacturer models.