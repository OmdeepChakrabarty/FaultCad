#!/usr/bin/env python3
"""Regenerate multi-node procedural .glb previews + subparts metadata.

Stdlib only. For every component registered in cadlib.PROCEDURAL_BUILDERS:
  1. build the parametric sub-parts and write kb/assets/previews/<id>.glb
     (one named child node per sub-part);
  2. document the exact subpart list in kb/components/<id>.json
     ("subparts": [names...]);
  3. create KB entries for new category components when missing.

Run:  python3 tools/gen_previews.py
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import cadlib  # noqa: E402

COMPONENTS = os.path.join(ROOT, "kb", "components")
PREVIEWS = os.path.join(ROOT, "kb", "assets", "previews")

# New representative components across the 7 categories.
NEW_COMPONENTS = {
    "electric-motor-proxy": {
        "category": "power_generation",
        "label": "Electric motor (proxy, multi-part)",
        "summary": "Parametric TEFC motor proxy: stator housing, cooling fins, rotor shaft, endbells, fan cowl, terminal box. Educational multi-node model.",
        "parameters": {"rated_power_kw": {"value": 30, "unit": "kW"},
                       "poles": {"value": 4}},
        "bbox": [130, 240, 130],
        "mates": ["coupling-100mm", "marine-gearbox-proxy"],
    },
    "belt-drive-proxy": {
        "category": "power_transmission",
        "label": "Belt drive (proxy, multi-part)",
        "summary": "Parametric belt drive: driver pulley, driven pulley, toothed belt with tangent construction. Educational multi-node model.",
        "parameters": {"ratio": {"value": 1.6, "verified": "exact arithmetic"}},
        "bbox": [360, 150, 80],
        "mates": ["electric-motor-proxy", "pulley-gt2-16t"],
    },
    "centrifugal-pump-proxy": {
        "category": "fluid_systems",
        "label": "Centrifugal pump (proxy, multi-part)",
        "summary": "Parametric end-suction pump: volute casing, impeller with vanes, suction/discharge flanges, shaft seal, bearing housing. Educational multi-node model.",
        "parameters": {"rated_power_kw": {"value": 7.5, "unit": "kW"},
                       "impeller_r_mm": {"value": 70}},
        "bbox": [220, 240, 220],
        "mates": ["coupling-100mm", "sea-water-strainer-50mm", "valve-body-dn25"],
    },
    "mounting-bracket-proxy": {
        "category": "structural",
        "label": "Mounting bracket (proxy, multi-part)",
        "summary": "Parametric fabricated bracket: base plate, gussets, isolator pad, hex bolts. Educational multi-node model.",
        "parameters": {"plate_w_mm": {"value": 200}},
        "bbox": [220, 100, 170],
        "mates": ["silent-mount-400"],
    },
    "radiator-fan-proxy": {
        "category": "thermal",
        "label": "Radiator + axial fan (proxy, multi-part)",
        "summary": "Parametric cooling module: upper/lower tanks, fin core matrix, coolant tubes, shroud frame, fan hub and blades. Educational multi-node model.",
        "parameters": {"core_w_mm": {"value": 400},
                       "airflow_m3_h": {"value": None, "note": "datasheet"}},
        "bbox": [430, 330, 100],
        "mates": ["closed-loop-heat-exchanger", "mounting-bracket-proxy"],
    },
    "corner-suspension-proxy": {
        "category": "vehicle_systems",
        "label": "Corner suspension + brake (proxy, multi-part)",
        "summary": "Parametric vehicle corner: wheel rim, tire, brake disc, caliper, pads, knuckle, wishbones, coilover, damper, tie rod. Educational multi-node model.",
        "parameters": {"wheel_r_mm": {"value": 220}},
        "bbox": [520, 520, 520],
        "mates": ["mounting-bracket-proxy"],
    },
    "battery-inverter-proxy": {
        "category": "electrical",
        "label": "Battery inverter (proxy, multi-part)",
        "summary": "Parametric HV inverter pack: enclosure, cell modules, busbars, heatsink, HV connectors, current sensor, control PCB. Educational multi-node model.",
        "parameters": {"nominal_voltage_v": {"value": 400},
                       "rated_power_kw": {"value": 60}},
        "bbox": [540, 340, 240],
        "mates": ["electric-motor-proxy"],
    },
}


def _component_template(cid, spec):
    return {
        "id": cid,
        "type": "component",
        "category": spec["category"],
        "label": spec["label"],
        "summary": spec["summary"],
        "subparts": [],
        "parameters": spec["parameters"],
        "geometry": {"bbox_mm": spec["bbox"], "volume_mm3": None},
        "asset": {"preview_glb": "assets/previews/%s.glb" % cid},
        "interfaces": [],
        "connections": {"accepts": [], "mates_with": spec["mates"],
                        "joint": "conceptual"},
        "governing": {"principles": ["PR-ASM-01", "PR-MAT-01"]},
        "checks": ["conceptual proxy only"],
        "provenance": {"source": "authored parametric conceptual proxy (no real part)",
                       "license": "CC0-1.0"},
    }


def main():
    os.makedirs(PREVIEWS, exist_ok=True)
    created, updated = [], []
    for cid, builder in sorted(cadlib.PROCEDURAL_BUILDERS.items()):
        subparts = builder()
        names = [s["name"] for s in subparts]
        # 1. regenerate the committed multi-node preview
        cadlib.write_glb_assembly(os.path.join(PREVIEWS, cid + ".glb"), subparts)
        # 2. component JSON metadata
        path = os.path.join(COMPONENTS, cid + ".json")
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                entry = json.load(f)
            if entry.get("asset", {}).get("preview_glb", "").endswith(".glb"):
                entry["asset"]["preview_glb"] = "assets/previews/%s.glb" % cid
            entry["subparts"] = names
            with open(path, "w", encoding="utf-8") as f:
                json.dump(entry, f, indent=1)
            updated.append(cid)
        elif cid in NEW_COMPONENTS:
            entry = _component_template(cid, NEW_COMPONENTS[cid])
            entry["subparts"] = names
            with open(path, "w", encoding="utf-8") as f:
                json.dump(entry, f, indent=1)
            created.append(cid)
    # 3. refresh _index.json
    idx_path = os.path.join(COMPONENTS, "_index.json")
    idx = {"schema": "0.1", "count": 0, "components": []}
    if os.path.isfile(idx_path):
        with open(idx_path, encoding="utf-8") as f:
            idx = json.load(f)
    known = {c["id"] for c in idx.get("components", [])}
    for cid in created:
        if cid not in known:
            spec = NEW_COMPONENTS[cid]
            idx["components"].append({"id": cid, "label": spec["label"],
                                      "category": spec["category"]})
            known.add(cid)
    n = sum(1 for f in sorted(os.listdir(COMPONENTS))
            if f.endswith(".json") and not f.startswith("_"))
    idx["count"] = n
    with open(idx_path, "w", encoding="utf-8") as f:
        json.dump(idx, f, indent=1)
    print("created components: %s" % created)
    print("updated previews+subparts for %d components" % len(updated))
    print("index count: %d" % n)


if __name__ == "__main__":
    main()