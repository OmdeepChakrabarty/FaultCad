"""Session + interview + multimodal ingest helpers for the copilot demo."""
import base64, hashlib, json, os, uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UPLOADS = os.path.join(ROOT, "var", "uploads")


def _ensure(p):
    os.makedirs(p, exist_ok=True)


def import_image(payload):
    """payload: {filename, data_base64[, mark_px, target_category]}.
    Size/type-capped; never trusts extension.

    Optional region-of-interest marking: `mark_px: [x, y]` is the pixel the
    user marked as the repair/build location and `target_category` names a
    KB component category. When present, the matching assembly is suggested
    so the UI can open its interactive interview immediately.
    """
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
    out = {"filename": name, "stored_path": path, "sha256": sha, "size": len(data),
           "source": "measured", "notes": "scale unknown unless a reference dimension is supplied"}
    # ---- optional image region-of-interest / marking support ----
    mark_px = payload.get("mark_px")
    target_category = str(payload.get("target_category", "")).strip()
    if mark_px is not None:
        if (not isinstance(mark_px, (list, tuple)) or len(mark_px) != 2
                or not all(isinstance(v, (int, float)) and not isinstance(v, bool)
                           and 0 <= float(v) <= 100000 for v in mark_px)):
            raise ValueError("mark_px must be [x, y] pixel coordinates")
        out["mark_px"] = [float(mark_px[0]), float(mark_px[1])]
    if target_category:
        suggested = CATEGORY_ASSEMBLY.get(target_category)
        if suggested:
            out["suggested_assembly"] = suggested
            out["suggested_label"] = "matching assembly for category '%s'" % target_category
            out["interview_ready"] = True
            out["notes"] = ("marked region maps to %s; open the %s interview "
                            "to size it" % (target_category, suggested))
        else:
            out["suggested_assembly"] = None
            out["notes"] = ("category '%s' has no assembly mapping; "
                            "scale unknown unless a reference dimension is supplied"
                            % target_category)
    return out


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
        "ASM-MOTOR-DRIVE-01": [
            {"name": "required_power_kw", "unit": "kW", "type": "number",
             "why": "CHK-COOLING-SIZING; motor frame and inverter current follow power",
             "range": [0.5, 400], "default": 30},
            {"name": "budget_band", "unit": "enum", "type": "enum",
             "options": ["budget", "standard", "premium"],
             "why": "liquid cooling and larger packs are budget-gated", "range": None,
             "default": "standard"},
            {"name": "cooling_mode", "unit": "enum", "type": "enum",
             "options": ["air", "liquid"], "why": "CHK-COOLING-SIZING above ~30 kW",
             "range": None, "default": "air"},
            {"name": "max_temp_c", "unit": "degC", "type": "number",
             "why": "CHK-MOTOR-THERMAL winding/insulation class", "range": [40, 150],
             "default": 80},
            {"name": "envelope_limit_mm", "unit": "mm", "type": "number",
             "why": "CHK-ENVELOPE frame size must fit the bay", "range": [100, 2000],
             "default": 400},
        ],
        "ASM-PUMP-SKID-01": [
            {"name": "required_power_kw", "unit": "kW", "type": "number",
             "why": "pump duty point; CHK-STRAINER-CAPACITY follows flow",
             "range": [0.5, 60], "default": 5.5},
            {"name": "flow_rate_lpm", "unit": "L/min", "type": "number",
             "why": "CHK-STRAINER-CAPACITY; >600 L/min needs the 75 mm strainer",
             "range": [10, 3000], "default": 400},
            {"name": "budget_band", "unit": "enum", "type": "enum",
             "options": ["budget", "standard", "premium"], "why": "gates the 75 mm swap",
             "range": None, "default": "standard"},
            {"name": "max_temp_c", "unit": "degC", "type": "number",
             "why": "CHK-FLUID-TEMP seal material rating", "range": [5, 95], "default": 45},
            {"name": "ambient_water_temp_c", "unit": "degC", "type": "number",
             "why": "NPSH margin; CHK-PUMP-NPSH", "range": [-5, 40], "default": 25},
        ],
        "ASM-VEHICLE-CORNER-01": [
            {"name": "budget_band", "unit": "enum", "type": "enum",
             "options": ["budget", "standard", "premium"],
             "why": "CHK-PAD-DUTY pad compound and rotor upgrades are budget-gated",
             "range": None, "default": "standard"},
            {"name": "required_power_kw", "unit": "kW", "type": "number",
             "why": "drive power sets braking duty on CHK-BRAKE-THERMAL",
             "range": [20, 1000], "default": 150},
            {"name": "max_temp_c", "unit": "degC", "type": "number",
             "why": "disc surface limit; above ~450 degC pads fade", "range": [100, 700],
             "default": 350},
            {"name": "cooling_mode", "unit": "enum", "type": "enum",
             "options": ["passive", "ducted"], "why": "ducted calipers for sustained duty",
             "range": None, "default": "passive"},
            {"name": "envelope_limit_mm", "unit": "mm", "type": "number",
             "why": "wheel/brake package must fit the rim", "range": [300, 1000],
             "default": 520},
        ],
        "ASM-THERMAL-MODULE-01": [
            {"name": "required_power_kw", "unit": "kW", "type": "number",
             "why": "heat rejection duty; CHK-REJECTION-CAPACITY", "range": [5, 500],
             "default": 60},
            {"name": "budget_band", "unit": "enum", "type": "enum",
             "options": ["budget", "standard", "premium"],
             "why": "staged cores and oversize exchangers are budget-gated",
             "range": None, "default": "standard"},
            {"name": "cooling_mode", "unit": "enum", "type": "enum",
             "options": ["closed loop", "sea water", "fresh water"],
             "why": "loop architecture", "range": None, "default": "closed loop"},
            {"name": "max_temp_c", "unit": "degC", "type": "number",
             "why": "coolant ceiling vs boiling margin", "range": [60, 120], "default": 95},
            {"name": "ambient_water_temp_c", "unit": "degC", "type": "number",
             "why": "CHK-FAN-STAGING vs adverse ambient", "range": [-5, 45], "default": 25},
        ],
    }
    return (slots.get(assembly_id) or [])[:5]


# Category -> assembly suggestion used by image ROI import.
CATEGORY_ASSEMBLY = {
    "power_generation": "ASM-MOTOR-DRIVE-01",
    "power_transmission": "ASM-GEARTRAIN-01",
    "fluid_systems": "ASM-PUMP-SKID-01",
    "structural": "ASM-ENGINE-BAY-01",
    "thermal": "ASM-THERMAL-MODULE-01",
    "vehicle_systems": "ASM-VEHICLE-CORNER-01",
    "electrical": "ASM-MOTOR-DRIVE-01",
    "engines": "ASM-ENGINE-BAY-01",
    "bearings": "ASM-ENGINE-BAY-01",
    "gears": "ASM-GEARTRAIN-01",
    "shafts": "ASM-GEARTRAIN-01",
    "drives": "ASM-GEARTRAIN-01",
}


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


def _kb_subparts(component_id):
    """Subpart names documented for a component (empty list if unknown)."""
    try:
        p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "kb", "components", component_id + ".json")
        with open(p, encoding="utf-8") as f:
            return list((json.load(f) or {}).get("subparts") or [])
    except Exception:
        return []


def _subpart_swaps(added, removed, modified):
    """Derive subpart-level swap entries from a part-level diff.

    Each entry: {part, subpart, action} where action is "added" (green),
    "modified" (amber) or "removed" (red ghost) so the viewer can tint the
    exact child mesh nodes inside the assembly GLB.
    """
    swaps = []
    for cid in added:
        for sp in _kb_subparts(cid):
            swaps.append({"part": cid, "subpart": sp, "action": "added"})
    for m in modified:
        cid = m.get("part")
        subs = [m["subpart"]] if m.get("subpart") else _kb_subparts(cid)
        for sp in subs:
            swaps.append({"part": cid, "subpart": sp, "action": "modified",
                          "param": m.get("param"), "before": m.get("before"),
                          "after": m.get("after")})
    for cid in removed:
        for sp in _kb_subparts(cid):
            swaps.append({"part": cid, "subpart": sp, "action": "removed"})
    return swaps


def _finalize(assembly_id, answers, checks, added, removed, modified,
              accepted, refused):
    """Shared tail: placements, label, subpart_swaps."""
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
        "subpart_swaps": _subpart_swaps(added, removed, modified),
    }


def configure(assembly_id, answers):
    """Dispatch to the per-assembly rule engine (deterministic, labeled)."""
    handlers = {
        "ASM-MOTOR-DRIVE-01": _configure_motor_drive,
        "ASM-PUMP-SKID-01": _configure_pump_skid,
        "ASM-VEHICLE-CORNER-01": _configure_vehicle_corner,
        "ASM-THERMAL-MODULE-01": _configure_thermal_module,
    }
    handler = handlers.get(assembly_id, _configure_engine_bay)
    return handler(assembly_id, dict(answers or {}))


def _configure_engine_bay(assembly_id, answers):
    """Engine-bay rule engine (original behavior, unchanged)."""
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
    # Proposed placement graph + label + subpart_swaps are shared.
    return _finalize(assembly_id, answers, checks, added, removed, modified,
                     accepted, refused)


def _configure_motor_drive(assembly_id, answers):
    """Electric motor + inverter sizing rules."""
    power = float(answers.get("required_power_kw", 30))
    budget = answers.get("budget_band", "standard")
    mode = answers.get("cooling_mode", "air")
    max_t = float(answers.get("max_temp_c", 80))
    checks, added, removed, modified, accepted, refused = [], [], [], [], [], []

    if power > 30 and mode == "air":
        if budget == "budget":
            refused.append({
                "part": "electric-motor-proxy",
                "reason": "budget band cannot cover the liquid-cooling conversion above 30 kW",
                "alternative": "raise budget to 'standard' and switch cooling_mode to 'liquid'"})
            checks.append({"rule": "CHK-COOLING-SIZING", "pass": False,
                           "label": "blocked-by-rules",
                           "detail": "air cooling retained; liquid conversion refused under budget band",
                           "alternative": refused[-1]["alternative"]})
        else:
            modified.append({"part": "electric-motor-proxy", "subpart": "cooling_fins",
                             "param": "cooling", "before": "air (fins)",
                             "after": "liquid jacket"})
            accepted.append("electric-motor-proxy cooling_fins -> liquid-cooled "
                            "jacket conversion (subpart swap, validated)")
            checks.append({"rule": "CHK-COOLING-SIZING", "pass": True,
                           "label": "verified-arithmetic",
                           "detail": f"{power} kW with liquid cooling: conversion accepted"})
    else:
        checks.append({"rule": "CHK-COOLING-SIZING", "pass": True,
                       "label": "verified-arithmetic",
                       "detail": f"{power} kW within the "
                                 f"{'air-cooled' if mode == 'air' else 'liquid-cooled'} band"})
    checks.append({"rule": "CHK-MOTOR-THERMAL", "pass": None,
                   "label": "requires-real-solver-or-datasheet",
                   "detail": f"winding temperature at {max_t} degC ceiling: thermal "
                             "simulation or insulation-class datasheet required"})
    if power > 100:
        if budget == "budget":
            refused.append({
                "part": "battery-inverter-proxy",
                "reason": "budget band cannot cover the extra cell modules needed above 100 kW",
                "alternative": "raise budget to 'standard' for the enlarged pack"})
            checks.append({"rule": "CHK-ENVELOPE", "pass": False,
                           "label": "blocked-by-rules",
                           "detail": "pack enlargement refused under budget band",
                           "alternative": refused[-1]["alternative"]})
        else:
            modified.append({"part": "battery-inverter-proxy",
                             "subpart": "cell_modules",
                             "param": "module_count", "before": "8 modules",
                             "after": "12 modules"})
            accepted.append("battery-inverter-proxy cell_modules enlarged for "
                            f"{power} kW (subpart modification)")
            checks.append({"rule": "CHK-ENVELOPE", "pass": True,
                           "label": "verified-arithmetic",
                           "detail": f"{power} kW: pack enlargement accepted"})
    else:
        checks.append({"rule": "CHK-ENVELOPE", "pass": True,
                       "label": "verified-arithmetic",
                       "detail": f"{power} kW within the standard pack current rating"})
    if max_t >= 90:
        modified.append({"part": "battery-inverter-proxy",
                         "subpart": "heatsink_plate",
                         "param": "heatsink", "before": "standard",
                         "after": "extended"})
    return _finalize(assembly_id, answers, checks, added, removed, modified,
                     accepted, refused)


def _configure_pump_skid(assembly_id, answers):
    """Pump skid sizing rules (flow-driven strainer swap, seal material)."""
    power = float(answers.get("required_power_kw", 5.5))
    flow = float(answers.get("flow_rate_lpm", 400))
    budget = answers.get("budget_band", "standard")
    max_t = float(answers.get("max_temp_c", 45))
    checks, added, removed, modified, accepted, refused = [], [], [], [], [], []

    if flow > 600:
        if budget == "budget":
            refused.append({
                "part": "sea-water-strainer-50mm",
                "reason": "budget band cannot cover the 75 mm strainer required above 600 L/min",
                "alternative": "raise budget to 'standard' and use sea-water-strainer-75mm"})
            checks.append({"rule": "CHK-STRAINER-CAPACITY", "pass": False,
                           "label": "blocked-by-rules",
                           "detail": "50 mm strainer retained; swap refused under budget band",
                           "alternative": refused[-1]["alternative"]})
        else:
            removed.append("sea-water-strainer-50mm")
            added.append("sea-water-strainer-75mm")
            accepted.append("sea-water-strainer-50mm -> sea-water-strainer-75mm "
                            f"({flow:.0f} L/min exceeds the 50 mm concept rating)")
            checks.append({"rule": "CHK-STRAINER-CAPACITY", "pass": True,
                           "label": "verified-arithmetic",
                           "detail": f"{flow:.0f} L/min: 75 mm strainer swap accepted"})
    else:
        checks.append({"rule": "CHK-STRAINER-CAPACITY", "pass": True,
                       "label": "verified-arithmetic",
                       "detail": f"{flow:.0f} L/min within the 50 mm strainer band"})
    checks.append({"rule": "CHK-PUMP-NPSH", "pass": None,
                   "label": "requires-real-solver-or-datasheet",
                   "detail": f"NPSH margin at {power} kW duty: pump curve datasheet required"})
    if max_t > 60:
        modified.append({"part": "centrifugal-pump-proxy", "subpart": "shaft_seal",
                         "param": "seal_material", "before": "NBR",
                         "after": "Viton (high-temp)"})
        accepted.append("centrifugal-pump-proxy shaft_seal upgraded for "
                        f"{max_t:.0f} degC fluid (subpart modification)")
    checks.append({"rule": "CHK-FLUID-TEMP", "pass": max_t <= 85,
                   "label": "verified-arithmetic",
                   "detail": f"fluid at {max_t:.0f} degC "
                             f"{'within' if max_t <= 85 else 'exceeds'} the 85 degC seal band"})
    return _finalize(assembly_id, answers, checks, added, removed, modified,
                     accepted, refused)


def _configure_vehicle_corner(assembly_id, answers):
    """Corner brake/suspension upgrade rules."""
    budget = answers.get("budget_band", "standard")
    power = float(answers.get("required_power_kw", 150))
    max_t = float(answers.get("max_temp_c", 350))
    mode = answers.get("cooling_mode", "passive")
    checks, added, removed, modified, accepted, refused = [], [], [], [], [], []

    if budget == "premium":
        modified.append({"part": "corner-suspension-proxy", "subpart": "brake_pads",
                         "param": "pad_compound", "before": "organic",
                         "after": "sintered"})
        accepted.append("corner-suspension-proxy brake_pads upgraded to sintered "
                        "compound (subpart modification, premium band)")
        checks.append({"rule": "CHK-PAD-DUTY", "pass": True,
                       "label": "verified-arithmetic",
                       "detail": "premium band: sintered pads accepted for sustained duty"})
    else:
        checks.append({"rule": "CHK-PAD-DUTY", "pass": True,
                       "label": "verified-arithmetic",
                       "detail": "organic pads retained; upgrade requires premium band"})
    if power > 200:
        if budget == "budget":
            refused.append({
                "part": "corner-suspension-proxy",
                "reason": "budget band cannot cover the vented oversized rotor needed above 200 kW",
                "alternative": "raise budget to 'standard' for the rotor upgrade"})
            checks.append({"rule": "CHK-BRAKE-THERMAL", "pass": False,
                           "label": "blocked-by-rules",
                           "detail": "rotor upgrade refused under budget band",
                           "alternative": refused[-1]["alternative"]})
        else:
            modified.append({"part": "corner-suspension-proxy",
                             "subpart": "brake_disc_rotor",
                             "param": "rotor_type", "before": "solid",
                             "after": "vented oversized"})
            accepted.append("corner-suspension-proxy brake_disc_rotor vented "
                            f"upgrade for {power:.0f} kW duty (subpart modification)")
            checks.append({"rule": "CHK-BRAKE-THERMAL", "pass": True,
                           "label": "verified-arithmetic",
                           "detail": f"{power:.0f} kW duty: vented rotor accepted"})
    else:
        checks.append({"rule": "CHK-BRAKE-THERMAL", "pass": None,
                       "label": "requires-real-solver-or-datasheet",
                       "detail": f"disc temperature at {power:.0f} kW duty must be "
                                 "confirmed by a brake thermal model"})
    if mode == "ducted":
        modified.append({"part": "corner-suspension-proxy", "subpart": "caliper_body",
                         "param": "cooling", "before": "passive", "after": "ducted"})
    if max_t > 450:
        checks.append({"rule": "CHK-BRAKE-THERMAL", "pass": False,
                       "label": "blocked-by-rules",
                       "detail": f"{max_t:.0f} degC disc limit exceeds the pad class ceiling "
                                 "(~450 degC); no safe swap in this KB"})
    return _finalize(assembly_id, answers, checks, added, removed, modified,
                     accepted, refused)


def _configure_thermal_module(assembly_id, answers):
    """Heat rejection module sizing rules."""
    power = float(answers.get("required_power_kw", 60))
    budget = answers.get("budget_band", "standard")
    max_t = float(answers.get("max_temp_c", 95))
    ambient = float(answers.get("ambient_water_temp_c", 25))
    checks, added, removed, modified, accepted, refused = [], [], [], [], [], []

    if power > 45 or ambient >= 30:
        if budget == "budget":
            refused.append({
                "part": "radiator-fan-proxy",
                "reason": "budget band cannot cover the staged fan/core oversize needed for "
                          f"{power:.0f} kW at {ambient:.0f} degC ambient",
                "alternative": "raise budget to 'standard' for the staged core"})
            checks.append({"rule": "CHK-FAN-STAGING", "pass": False,
                           "label": "blocked-by-rules",
                           "detail": "single-stage fan retained; staging refused under budget band",
                           "alternative": refused[-1]["alternative"]})
        else:
            modified.append({"part": "radiator-fan-proxy", "subpart": "fan_blades",
                             "param": "staging", "before": "single stage",
                             "after": "staged two-speed"})
            modified.append({"part": "radiator-fan-proxy",
                             "subpart": "fin_core_matrix",
                             "param": "core_rows", "before": "2 rows",
                             "after": "3 rows"})
            accepted.append("radiator-fan-proxy fan_blades + fin_core_matrix staged "
                            f"for {power:.0f} kW at {ambient:.0f} degC (subpart modifications)")
            checks.append({"rule": "CHK-FAN-STAGING", "pass": True,
                           "label": "verified-arithmetic",
                           "detail": "staged fan and deeper core accepted"})
    else:
        checks.append({"rule": "CHK-FAN-STAGING", "pass": True,
                       "label": "verified-arithmetic",
                       "detail": f"{power:.0f} kW at {ambient:.0f} degC within "
                                 "single-stage band"})
    checks.append({"rule": "CHK-REJECTION-CAPACITY", "pass": None,
                   "label": "requires-real-solver-or-datasheet",
                   "detail": f"{power:.0f} kW rejection must be confirmed against core "
                             "and exchanger datasheets (no capacity number assumed)"})
    if max_t >= 100:
        checks.append({"rule": "CHK-REJECTION-CAPACITY", "pass": False,
                       "label": "blocked-by-rules",
                       "detail": f"{max_t:.0f} degC coolant ceiling leaves no boiling "
                                 "margin; pressurised cap required"})
    return _finalize(assembly_id, answers, checks, added, removed, modified,
                     accepted, refused)
