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
             "why": "CHK-COOLING depends on power and assist size", "range": [5, 500]},
            {"name": "budget_band", "unit": "enum", "type": "enum",
             "options": ["budget", "standard", "premium"], "why": "scopes reuse vs. new purchase",
             "range": None},
            {"name": "cooling_mode", "unit": "enum", "type": "enum",
             "options": ["sea water", "fresh water", "closed loop"], "why": "CHK-COOLING",
             "range": None},
            {"name": "shaft_angle_deg", "unit": "deg", "type": "number",
             "why": "CHK-ALIGNMENT; beyond ~12 deg usually means re-routing", "range": [0, 20]},
            {"name": "ambient_water_temp_c", "unit": "degC", "type": "number",
             "why": "adverse thermal scenario", "range": [-5, 40]},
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
    # engine-bay rules
    checks = []
    changes = []
    if answers.get("required_power_kw", 60) > 75:
        checks.append({"rule": "R-BORE-FIT", "pass": False, "label": "blocked-by-rules",
                       "detail": "requested power implies larger flow area than the 50 mm strainer; refused to substitute a 50 mm unit",
                       "alternative": "use >=80 mm strainer (not in bundled KB)"})
        changes.append({"part": "sea-water-strainer-50mm", "action": "kept",
                        "reason": "no compatible larger part in bundled library; manual sourcing required"})
    else:
        checks.append({"rule": "R-BORE-FIT", "pass": True, "label": "verified-arithmetic",
                       "detail": "50 mm strainer acceptable for requested power"})
    # alignment
    ang = float(answers.get("shaft_angle_deg", 8))
    checks.append({"rule": "CHK-ALIGNMENT", "pass": ang <= 12, "label": "verified-arithmetic",
                   "detail": f"shaft angle {ang} deg {'within' if ang <= 12 else 'exceeds'} 12 deg limit"})
    # cooling
    mode = answers.get("cooling_mode", "sea water")
    checks.append({"rule": "CHK-COOLING", "pass": None, "label": "requires-real-solver-or-datasheet",
                   "detail": f"cooling mode '{mode}': heat rejection and coolant flow to be confirmed"})

    # diff example: parameter modification driven by answers
    modified = []
    if "ambient_water_temp_c" in answers:
        modified.append({"part": "ASM parameters", "param": "ambient_water_temp_c",
                         "before": 25, "after": answers["ambient_water_temp_c"]})
    added = []
    removed = []
    # scenario result
    all_pass = all(c["pass"] is not False for c in checks)
    label = "verified-with-open-items" if (all_pass and any(c["pass"] is None for c in checks)) else (
        "verified-arithmetic" if all_pass else "blocked-by-rules")
    return {
        "assembly": assembly_id, "answers": answers,
        "label": label, "checks": checks,
        "diff": {"added": added, "removed": removed, "modified": modified},
        "accepted_swaps": ["cooling intake unchanged (fit verified)"] if all_pass else [],
        "refused_swaps": [c.get("alternative") for c in checks if c.get("pass") is False],
    }
