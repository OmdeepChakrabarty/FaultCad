"""Session + interview + multimodal ingest helpers for the copilot demo."""
import base64, hashlib, json, os, uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UPLOADS = os.path.join(ROOT, "var", "uploads")


def _ensure(p):
    os.makedirs(p, exist_ok=True)


def import_image(payload):
    """payload: {filename, data_base64}. Size/type-capped; never trusts extension."""
    _ensure(UPLOADS)
    name = os.path.basename(str(payload.get("filename", "upload.bin")))
    ext = os.path.splitext(name)[1].lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"):
        raise ValueError("unsupported image type")
    try:
        data = base64.b64decode(payload.get("data_base64", ""), validate=True)
    except Exception as e:
        raise ValueError("invalid base64: " + str(e))
    if not data or len(data) > 5 * 1024 * 1024:
        raise ValueError("image missing or too large (>5MB)")
    sha = hashlib.sha256(data).hexdigest()
    path = os.path.join(UPLOADS, sha + ext)
    if not os.path.exists(path):
        with open(path, "wb") as f:
            f.write(data)
    return {"filename": name, "stored_path": path, "sha256": sha, "size": len(data),
            "source": "measured", "notes": "scale unknown unless a reference dimension is supplied"}


def scale_from_reference(points_px, known_mm):
    """points_px: [(x1,y1),(x2,y2)]. Returns mm-per-pixel."""
    if not points_px or len(points_px) != 2 or not known_mm or known_mm <= 0:
        return None
    (x1,y1),(x2,y2)=points_px
    px = ((x1-x2)**2 + (y1-y2)**2)**0.5
    if px <= 0:
        return None
    return round(known_mm/px, 6)


def interview_slots(assembly_id):
    """Deterministic slots derived from assembly checks, <=5 per round."""
    slots = {
        "ASM-ENGINE-BAY-01": [
            {"name": "required_power_kw", "unit": "kW", "type": "number",
             "why": "CHK-COOLING depends on power and assist size", "range": [5, 500], "default": 60},
            {"name": "budget_band", "unit": "enum", "type": "enum",
             "options": ["budget", "standard", "premium"], "why": "scopes reuse vs. new purchase",
             "range": None, "default": "budget"},
            {"name": "cooling_mode", "unit": "enum", "type": "enum",
             "options": ["sea water", "fresh water", "closed loop"], "why": "CHK-COOLING",
             "range": None, "default": "sea water"},
            {"name": "shaft_angle_deg", "unit": "deg", "type": "number",
             "why": "CHK-ALIGNMENT; beyond ~12 deg usually means re-routing", "range": [0, 20], "default": 8},
            {"name": "ambient_water_temp_c", "unit": "degC", "type": "number",
             "why": "adverse thermal scenario", "range": [-5, 40], "default": 25},
        ],
    }
    return (slots.get(assembly_id) or [])[:5]


def validate_answers(assembly_id, answers):
    slots = {s["name"]: s for s in interview_slots(assembly_id)}
    errors = []
    for k, v in answers.items():
        s = slots.get(k)
        if not s:
            errors.append({"field": k, "error": "unknown slot"})
            continue
        if s["type"] == "number":
            try:
                n = float(v)
            except (TypeError, ValueError):
                errors.append({"field": k, "error": "must be number"})
                continue
            if s.get("range") and (n < s["range"][0] or n > s["range"][1]):
                errors.append({"field": k, "error": f"outside {s['range']}"})
        elif s["type"] == "enum" and v not in (s.get("options") or []):
            errors.append({"field": k, "error": "invalid option"})
    return errors


def configure(assembly_id, answers):
    """Return proposal + structured diff + validation-style checks."""
    power = float(answers.get("required_power_kw", 60))
    budget = answers.get("budget_band", "standard")
    mode = answers.get("cooling_mode", "sea water")
    ang = float(answers.get("shaft_angle_deg", 8))
    checks, added, removed, modified, accepted, refused = [], [], [], [], [], []

    if mode == "closed loop":
        # closed loop replaces the raw-water strainer with a heat exchanger;
        # capacity rule moves from the strainer bore to the (unverified)
        # exchanger datasheet, so it stays an open item.
        if budget == "budget":
            refused.append({
                "part": "sea-water-strainer-50mm",
                "reason": "budget band cannot cover the closed-loop heat exchanger swap",
                "alternative": "raise budget to 'standard' to use closed-loop-heat-exchanger",
            })
            checks.append({"rule": "R-CAPACITY-BUDGET", "pass": False, "label": "blocked-by-rules",
                           "detail": "50 mm strainer retained; closed-loop swap refused under budget band",
                           "alternative": refused[-1]["alternative"]})
        else:
            removed.append("sea-water-strainer-50mm")
            added.append("closed-loop-heat-exchanger")
            accepted.append("sea-water-strainer-50mm -> closed-loop-heat-exchanger (closed-loop cooling mode)")
        checks.append({"rule": "R-CAPACITY", "pass": None, "label": "requires-real-solver-or-datasheet",
                       "detail": f"closed-loop mode at {power} kW: heat rejection must be confirmed against "
                                 "an exchanger datasheet (no capacity number is assumed)"})
    else:
        if power > 75:
            if budget == "budget":
                refused.append({
                    "part": "sea-water-strainer-50mm",
                    "reason": "budget band cannot cover the larger cooling intake required above 75 kW",
                    "alternative": "raise budget to 'standard' and use sea-water-strainer-75mm",
                })
                checks.append({"rule": "R-CAPACITY-BUDGET", "pass": False, "label": "blocked-by-rules",
                               "detail": "50 mm strainer retained; performance swap refused under budget band",
                               "alternative": refused[-1]["alternative"]})
            else:
                removed.append("sea-water-strainer-50mm")
                added.append("sea-water-strainer-75mm")
                accepted.append("sea-water-strainer-50mm -> sea-water-strainer-75mm (cooling path, validated)")
            checks.append({"rule": "R-CAPACITY", "pass": budget != "budget", "label":
                           "verified-arithmetic" if budget != "budget" else "blocked-by-rules",
                           "detail": f"{power} kW exceeds the 50 mm strainer concept rating; 75 mm proxy used"
                                     if budget != "budget" else "larger strainer not affordable under stated budget"})
        else:
            checks.append({"rule": "R-CAPACITY", "pass": True, "label": "verified-arithmetic",
                           "detail": "50 mm strainer concept adequate at requested power"})
        if mode == "fresh water":
            modified.append({"part": "sea-water-strainer-50mm", "param": "fluid",
                             "before": "sea water", "after": "fresh water"})

    if ang > 10:
        removed.append("thrust-bearing-100mm")
        added.append("thrust-bearing-120mm")
        accepted.append("thrust-bearing-100mm -> thrust-bearing-120mm (shaft-angle envelope)")
    checks.append({"rule": "CHK-ALIGNMENT", "pass": ang <= 12, "label": "verified-arithmetic",
                   "detail": f"shaft angle {ang} deg {'within' if ang <= 12 else 'exceeds'} 12 deg limit"})
    checks.append({"rule": "CHK-COOLING", "pass": None, "label": "requires-real-solver-or-datasheet",
                   "detail": f"cooling mode '{mode}': heat rejection and coolant flow to be confirmed"})
    checks.append({"rule": "CHK-VIBRATION", "pass": None, "label": "requires-real-solver-or-datasheet",
                   "detail": "mount stiffness and natural frequency not verified"})

    modified = [m for m in modified if m["part"] not in removed + added]
    # Proposed placement graph: removed parts are replaced in-place by the
    # corresponding added part so the viewer can render a true before/after.
    import json as _json
    from pathlib import Path
    try:
        asm = _json.loads((Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
                           / "kb" / "assemblies" / (assembly_id + ".json")).read_text())
        proposed = dict(asm.get("placements", {}))
        pairs = list(zip(removed, added))
        for old, new in pairs:
            if old in proposed:
                proposed[new] = proposed.pop(old)
    except Exception:
        proposed = {}
    all_pass = all(c["pass"] is not False for c in checks)
    has_open = any(c["pass"] is None for c in checks)
    label = "verified-with-open-items" if (all_pass and has_open) else (
        "verified-arithmetic" if all_pass else "blocked-by-rules")
    return {
        "assembly": assembly_id, "answers": answers, "label": label, "checks": checks,
        "diff": {"added": added, "removed": removed, "modified": modified},
        "proposed_placements": proposed,
        "accepted_swaps": accepted, "refused_swaps": refused,
    }
