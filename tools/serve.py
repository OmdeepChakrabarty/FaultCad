#!/usr/bin/env python3
"""serve.py - HTTP backend for the mech-copilot (stdlib only)."""
import base64, hashlib, json, os, re, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "tools"))
import kb_agent, cadlib, copilot, sim  # noqa

WEB = os.path.join(HERE, "web")
KB = os.path.join(HERE, "kb")
LLM_URL = os.environ.get("LLM_URL", "")
LLM_MODEL = os.environ.get("LLM_MODEL", "local")
API_VERSION = "1"

# start automatic CAD bootstrap after first /api/system or at import time
cadlib.start_background(max_parts=10)

INTENTS = [
  {"name": "slow_down_gear_train",
   "pattern": r"(slow|reduce).*(speed|turn|rotat)|(turn|rotat|spin).*(too fast)|ratio",
   "assembly": "ASM-GEARTRAIN-01",
   "answer": ("To slow the output ~1.5x I propose increasing the driven gear from 30 to 45 teeth "
              "and moving the centre distance from 48 mm to 63 mm (C = m*(z1+z2)/2). "
              "Ratio goes 30/18=1.667 to 45/18=2.500, i.e. 1.50x slower output."),
   "changes": {"spur-gear-30t-m2": {"teeth": 45}, "centre_distance_mm": 63.0},
   "citations": ["PR-GTR-01"],
   "open_items": ["tooth strength at increased torque (CHK-TORQUE-RATING)",
                  "housing slots must move 15 mm or use adjustable centres",
                  "shaft/bore fit unchanged (6 mm)"]},
  {"name": "fourbar_check",
   "pattern": r"four.?bar|linkage|grashof|bind",
   "assembly": "ASM-FOURBAR-01",
   "answer": ("Checking the four-bar: with ground 150 / crank 60 / coupler 120 / rocker 80 the "
              "Grashof condition s+l <= p+q fails (210 > 200), so the crank cannot fully rotate - "
              "it is a double-rocker. To get full rotation, ground the SHORTEST link (60 mm) instead."),
   "changes": None,
   "citations": ["PR-4BAR-01", "PR-DOF-01"],
   "open_items": ["transmission-angle sweep over the working arc (numeric solve)"]},
  {"name": "valve_leak",
   "pattern": r"leak|weep|flange|gasket|valve",
   "assembly": "ASM-PIPEVALVE-01",
   "answer": ("Flange weep most often means gasket or bolt-torque problems, not the valve. "
              "Per SC-VALVE-LEAK-01: replace the gasket every time, clean both faces, "
              "finger-tight all bolts then torque in a cross sequence. Torque values must come "
              "from a human-verified table - I will not invent them."),
   "changes": None,
   "citations": ["SC-VALVE-LEAK-01", "PR-FST-01", "PR-TOL-01"],
   "open_items": ["torque values (human-verified table)", "pressure test per site procedure"]},
  {"name": "engine_bay_design",
   "pattern": r"engine|yacht|boat|marine|propulsion|install",
   "assembly": "ASM-ENGINE-BAY-01",
   "answer": ("Conceptual yarn engine installation retrieved. Every part here is a labeled proxy, not "
              "a manufacturer model. I will ask up to five questions, then propose validated changes "
              "and refuse any swap that fails a rule."),
   "changes": None,
   "citations": ["PR-ASM-01", "PR-BRG-01", "PR-SFT-01", "PR-THM-01"],
   "open_items": ["coolant flow, vibration mounts, and installation standards require human verification"]},
]


def llm_tool_call(prompt):
    if not LLM_URL:
        return None
    tools_desc = json.dumps([{"intent": i["name"], "assembly": i["assembly"]} for i in INTENTS])
    sysmsg = ("You are the planner for a mechanical KB agent. Pick ONE intent and reply with ONLY "
              "a JSON object {\"intent\": name}. Do not compute or invent any numbers. Intents: " + tools_desc)
    import urllib.request
    body = json.dumps({"model": LLM_MODEL, "messages": [
        {"role": "system", "content": sysmsg}, {"role": "user", "content": prompt}],
        "max_tokens": 60, "temperature": 0}).encode()
    req = urllib.request.Request(LLM_URL, data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            txt = json.load(r)["choices"][0]["message"]["content"]
        m = re.search(r"\{[^}]*\}", txt, re.S)
        if m:
            return json.loads(m.group(0)).get("intent")
    except Exception:
        return None
    return None


def agent_reply(prompt):
    intent_name = llm_tool_call(prompt)
    intent = None
    if intent_name:
        intent = next((i for i in INTENTS if i["name"] == intent_name), None)
    if intent is None:
        p = prompt.lower()
        best, best_n = None, 0
        for i in INTENTS:
            n = len(re.findall(i["pattern"], p))
            if n > best_n:
                best, best_n = i, n
        intent = best
    if intent is None:
        hits = kb_agent.kb_search(prompt)
        return {"api_version": API_VERSION, "label": "unverified-proposal",
                "answer": "No rule matched; here is what the KB contains:",
                "hits": hits, "citations": [], "open_items": ["answer is retrieval only"]}
    try:
        proposal = kb_agent.propose_change(intent["assembly"], intent["changes"] or {})
        label = proposal["label"]
        validation = proposal.get("validation", {})
    except Exception:
        label = "unverified-proposal"
        validation = {"results": [], "all_pass": False, "has_open_items": True}
    return {"api_version": API_VERSION, "label": label, "answer": intent["answer"],
            "changes": intent["changes"], "assembly": intent["assembly"],
            "validation": validation,
            "citations": intent["citations"], "open_items": intent["open_items"],
            "planner": ("llm" if intent_name else "regex-fallback")}


def device_probe():
    return {
        "has_kfd": os.path.exists("/dev/kfd"),
        "has_dri": os.path.exists("/dev/dri"),
        "rocm_smi": os.path.exists("/usr/bin/rocm-smi") or os.path.exists("/opt/rocm/bin/rocm-smi"),
    }


def llm_probe():
    if not LLM_URL:
        return {"configured": False, "backend": "offline", "model": None, "device": "cpu",
                "status": "ok"}
    import urllib.request
    try:
        req = urllib.request.Request(LLM_URL.replace("/chat/completions", "/models"), timeout=5)
        with urllib.request.urlopen(req, timeout=5) as r:
            json.loads(r.read())
        return {"configured": True, "backend": "openai-compatible",
                "model": LLM_MODEL, "device": ("gpu" if device_probe()["has_kfd"] else "cpu (claimed by server)"),
                "status": "reachable"}
    except Exception as e:
        return {"configured": True, "backend": "openai-compatible",
                "model": LLM_MODEL, "device": "unknown", "status": "unreachable: " + str(e)}


def system_info():
    lp = llm_probe()
    return {"api_version": API_VERSION, "backend": lp["backend"],
            "device": lp["device"], "model": lp.get("model"),
            "llm_status": lp["status"], "cad": cadlib.cad_state(),
            "device_probe": device_probe()}


def _assembly_with_preview(eid):
    e = kb_agent.kb_get(eid)
    if not e:
        return None
    pv = kb_agent.preview_paths(eid)
    preview = None
    for key in ("glb", "svg"):
        if pv and pv.get(key):
            rel = pv[key].split("kb/")[-1]
            if os.path.isfile(os.path.join(KB, rel)):
                preview = "/kb-assets/" + rel
                break
    if preview is None and e.get("type") == "component":
        # on-demand: fetch from the keyless CDN cache or generate the
        # multi-node procedural preview, then serve it from the cache dir.
        try:
            cadlib.resolve_or_fetch_glb(eid)
            if os.path.isfile(os.path.join(cadlib.GLB_CACHE, eid + ".glb")):
                preview = "/kb-assets/previews/" + eid + ".glb"
        except Exception:
            preview = None
    return {"entry": e, "preview": preview}


def error(code, message, status=400, detail=None):
    body = {"api_version": API_VERSION, "error": {"code": code, "message": message}}
    if detail is not None:
        body["error"]["detail"] = detail
    return status, body


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self):
        n = int(self.headers.get("Content-Length", 0))
        if n > 25 * 1024 * 1024:
            return None, "too large"
        raw = self.rfile.read(n) if n else b"{}"
        try:
            return json.loads(raw or b"{}"), None
        except json.JSONDecodeError as e:
            return None, str(e)

    def _static(self, path, ctype):
        try:
            with open(path, "rb") as f:
                self._send(200, f.read(), ctype)
        except OSError:
            self._send(404, {"error": {"code": "NOT_FOUND", "message": "not found"}})

    def _path_safe(self, rel):
        target = os.path.realpath(os.path.join(KB, rel))
        if not target.startswith(os.path.realpath(KB)):
            return None
        return target

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path in ("/", "/index.html"):
            return self._static(os.path.join(WEB, "index.html"), "text/html")
        if u.path == "/favicon.ico":
            return self._send(204, b"", "image/x-icon")
        if u.path.startswith("/web/"):
            p = os.path.realpath(os.path.join(WEB, u.path[len("/web/"):]))
            if not p.startswith(os.path.realpath(WEB) + os.sep) and p != os.path.realpath(WEB):
                return self._send(403, error("FORBIDDEN", "forbidden")[1])
            ctype = "application/javascript" if p.endswith(".js") else "text/css" if p.endswith(".css") else "application/octet-stream"
            return self._static(p, ctype)
        if u.path == "/api/kb":
            counts = kb_agent.kb_stats()
            entries = []
            for kind, pool in (("component", kb_agent._COMPONENTS), ("assembly", kb_agent._ASSEMBLIES),
                               ("principle", kb_agent._PRINCIPLES), ("scenario", kb_agent._SCENARIOS)):
                kb_agent._lazy()
                for eid, e in pool.items():
                    entries.append({"id": eid, "kind": kind,
                                    "label": e.get("label") or e.get("title") or eid})
            return self._send(200, {"api_version": API_VERSION, "counts": counts, "entries": entries})
        if u.path == "/api/entry":
            eid = (q.get("id", [""])[0])[:80]
            if not eid:
                sc, b = error("MISSING_ID", "missing id")
                return self._send(sc, b)
            r = _assembly_with_preview(eid)
            if r is None and kb_agent.kb_get(eid) is None:
                sc, b = error("UNKNOWN_ID", "unknown id", 404)
                return self._send(sc, b)
            if r is None:
                r = {"entry": kb_agent.kb_get(eid), "preview": None}
            return self._send(200, {"api_version": API_VERSION, **r})
        if u.path == "/api/assembly":
            eid = (q.get("id", [""])[0])[:80]
            asm = kb_agent.kb_get(eid)
            if not asm or asm.get("type") != "assembly":
                sc, b = error("UNKNOWN_ASSEMBLY", "unknown assembly", 404)
                return self._send(sc, b)
            return self._send(200, {"api_version": API_VERSION, "assembly": asm})
        if u.path == "/api/system":
            return self._send(200, system_info())
        if u.path == "/api/interview":
            asm = (q.get("assembly", ["ASM-ENGINE-BAY-01"])[0])[:80]
            return self._send(200, {"api_version": API_VERSION,
                                    "assembly": asm, "slots": copilot.interview_slots(asm)})
        if u.path.startswith("/kb-assets/"):
            rel = u.path[len("/kb-assets/"):]
            target = self._path_safe(rel)
            if not target or not os.path.isfile(target):
                # component previews may live in (or be generated into) the
                # gitignored cache: var/cache/previews/<name>.glb
                m = re.fullmatch(r"previews/([A-Za-z0-9._-]+\.glb)", rel)
                if m:
                    name = m.group(1)
                    cached = os.path.join(cadlib.GLB_CACHE, name)
                    if not os.path.isfile(cached):
                        try:
                            cadlib.resolve_or_fetch_glb(name[:-4])
                        except Exception:
                            pass
                    if os.path.isfile(cached):
                        return self._static(cached, "model/gltf-binary")
                sc, b = error("NOT_FOUND", "not found", 404)
                return self._send(sc, b)
            ctype = {"glb": "model/gltf-binary", "bin": "application/octet-stream",
                     "svg": "image/svg+xml", "stl": "model/stl", "step": "application/step",
                     "json": "application/json"}.get(rel.rsplit(".", 1)[-1], "application/octet-stream")
            return self._static(target, ctype)
        sc, b = error("NOT_FOUND", "unknown path", 404)
        self._send(sc, b)

    def do_POST(self):
        u = urlparse(self.path)
        if u.path == "/api/agent":
            data, err = self._read_json()
            if err:
                sc, b = error("BAD_JSON", err)
                return self._send(sc, b)
            prompt = str(data.get("prompt", ""))[:500]
            return self._send(200, agent_reply(prompt))
        if u.path == "/api/upload":
            data, err = self._read_json()
            if err:
                sc, b = error("BAD_JSON", err)
                return self._send(sc, b)
            try:
                r = copilot.import_image(data)
            except ValueError as e:
                sc, b = error("BAD_UPLOAD", str(e))
                return self._send(sc, b)
            return self._send(200, {"api_version": API_VERSION, **r})
        if u.path == "/api/configure":
            data, err = self._read_json()
            if err:
                sc, b = error("BAD_JSON", err)
                return self._send(sc, b)
            asm = str(data.get("assembly", ""))[:80]
            answers = data.get("answers") or {}
            if not isinstance(answers, dict):
                sc, b = error("BAD_ANSWERS", "answers must be object")
                return self._send(sc, b)
            errs = copilot.validate_answers(asm, answers)
            if errs:
                sc, b = error("INVALID_ANSWERS", "invalid answers", 400, errs)
                return self._send(sc, b)
            r = copilot.configure(asm, answers)
            return self._send(200, {"api_version": API_VERSION, **r})
        if u.path == "/api/sim":
            data, err = self._read_json()
            if err:
                sc, b = error("BAD_JSON", err)
                return self._send(sc, b)
            asm = str(data.get("assembly", "ASM-ENGINE-BAY-01"))[:80]
            rated = float(data.get("rated_power_kw", 60) or 60)
            area = float(data.get("area_m2", 2.0) or 2.0)
            mass = float(data.get("mass_kg", 300) or 300)
            cp = float(data.get("cp_j_per_kgk", 450) or 450)
            missing = ["coolant flow rate", "friction coefficient", "material grade"]
            scenarios = {}
            components = {}
            for name in ("nominal", "best", "adverse"):
                scenarios[name] = sim.thermal_engine_bay(rated, name, area, mass, cp, missing)
                components[name] = sim.thermal_components(asm, name, rated, area, mass, cp, missing)
            engine_ratios = sim.gear_ratio(18, 45)
            frames = []
            for i in range(0, 361, 10):
                sol = sim.fourbar_positions(150, 60, 120, 80, i)
                frames.append({"t": i, "fourbar_ok": sol is not None})
            return self._send(200, {"api_version": API_VERSION, "assembly": asm,
                                    "scenarios": scenarios, "components": components,
                                    "min_transmission_angle": sim.fourbar_min_transmission_angle(150, 60, 120, 80)[0],
                                    "propeller_rpm_factor": sim.kinematics_engine_bay(0, engine_ratios)["propeller_rpm_factor"],
                                    "note": "thermal outputs are estimates (lumped-capacitance)"})
        sc, b = error("NOT_FOUND", "unknown path", 404)
        self._send(sc, b)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    print(f"mech-copilot MVP on http://127.0.0.1:{port}  (LLM_URL={LLM_URL or 'not set -> regex planner'})")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
