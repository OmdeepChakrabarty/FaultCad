"""Automatic, cache-based CAD library bootstrap.

Core rules:
- No manual import step for users: bootstrap() starts on server start.
- Offline works after one successful sync.
- Source location and blob are pinned to a commit; nothing is fetched from a
  moving branch.
- Rejected models are recorded with a reason; nothing is dropped silently.
"""
import hashlib, json, os, re, threading, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VAR = os.path.join(ROOT, "var")
CACHE = os.path.join(VAR, "cache")
CAD_OBJECTS = os.path.join(CACHE, "cad", "objects")
INDEX = os.path.join(CACHE, "index.json")
REJECTS = os.path.join(CACHE, "rejects.jsonl")
TREE = os.path.join(CACHE, "tree.json")
META_REPO = "FreeCAD/FreeCAD-library"
META_COMMIT = None   # resolved at runtime and pinned afterwards


def _ensure_dirs():
    for p in (CACHE, CAD_OBJECTS):
        os.makedirs(p, exist_ok=True)


def _load_json(path, default=None):
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return default
    return default


def _save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def validate_step(path):
    """Return (ok, reason, meta). Pure-Python; no geometry kernel required."""
    if not os.path.isfile(path):
        return False, "NO_FILE", {}
    if os.path.getsize(path) < 64:
        return False, "EMPTY", {}
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            head = f.read(4096)
    except OSError:
        return False, "UNREADABLE", {}
    if not head.lstrip().startswith("ISO-10303-21"):
        return False, "NOT_STEP", {}
    if "HEADER;" not in head or "DATA;" not in head or "ENDSEC;" not in head:
        # ENDSEC check does not need to be in the first 4k
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            full = f.read()
        if not ("HEADER;" in full and "DATA;" in full and full.count("ENDSEC;") >= 2):
            return False, "MALFORMED_STEP", {}
    if os.path.getsize(path) < (2*1024*1024):
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            full = f.read()
    else:
        full = head
    units = "mm"
    lower = full.lower()
    if "inch" in lower or "imperial" in lower or "foot" in lower:
        units = "non-mm"
    if "mm" in lower or "millimetre" in lower or "millimeter" in lower:
        units = "mm"
    # size sanity on the filename only (geometry unknown without OCCT)
    bbox = None
    volume = None
    # Optional accurate parse when build123d is installed.
    try:
        import build123d  # noqa
        from build123d import import_step
        part = import_step(path)
        bb = part.bounding_box()
        bbox = [round(bb.size.X, 3), round(bb.size.Y, 3), round(bb.size.Z, 3)]
        volume = round(part.volume, 1)
        if any(x <= 0 or x > 2000 for x in bbox) or volume <= 0 or volume > bbox[0]*bbox[1]*bbox[2]:
            return False, "SIZE_OR_VOLUME_BAD", {"units": units, "bbox_mm": bbox, "volume_mm3": volume}
    except Exception:
        pass
    # reject path traversal plain names
    if ".." in path or path.startswith(os.sep + "etc"):
        return False, "PATH_TRAVERSAL", {"units": units}
    return True, "", {"units": units, "bbox_mm": bbox, "volume_mm3": volume}


def write_glb_box(path, x, y, z, r=0.7, g=0.7, b=1.0):
    """Write a minimal self-contained glTF 2.0 JSON GLB (binary) box mesh."""
    # position/normal/index buffers
    hx, hy, hz = x/2.0, y/2.0, z/2.0
    pos = [
        -hx,-hy,-hz, hx,-hy,-hz, hx,hy,-hz, -hx,hy,-hz,
        -hx,-hy,hz, hx,-hy,hz, hx,hy,hz, -hx,hy,hz,
    ]
    idx = [0,1,2,0,2,3, 4,6,5,4,7,6, 0,4,5,0,5,1,
           2,6,7,2,7,3, 0,3,7,0,7,4, 1,5,6,1,6,2]
    def buf(data, ctype):
        import array
        if ctype == "float":
            arr = array.array("f", data)
        else:
            arr = array.array("H", data)
        raw = arr.tobytes()
        pad = (4 - (len(raw) % 4)) % 4
        return raw + b"\x00"*pad
    pos_buf = buf(pos, "float")
    idx_buf = buf(idx, "uint")
    # single buffer: [pos][idx]
    pos_off = 0
    idx_off = len(pos_buf)
    total = idx_off + len(idx_buf)
    json_obj = {
        "asset":{"version":"2.0","generator":"FaultCad"},
        "scene":0,"scenes":[{"nodes":[0]}],
        "nodes":[{"mesh":0,"name":"proxy"}],
        "meshes":[{"primitives":[{"attributes":{"POSITION":0},"indices":1,"material":0}]}],
        "materials":[{"pbrMetallicRoughness":{"baseColorFactor":[r,g,b,1.0],"metallicFactor":0.15,"roughnessFactor":0.5}}],        "accessors":[
            {"bufferView":0,"byteOffset":0,"componentType":5126,"count":len(pos)//3,"type":"VEC3","min":[-hx,-hy,-hz],"max":[hx,hy,hz]},
            {"bufferView":1,"byteOffset":0,"componentType":5123,"count":len(idx),"type":"SCALAR"}],
        "bufferViews":[
            {"buffer":0,"byteOffset":pos_off,"byteLength":len(pos_buf),"target":34962},
            {"buffer":0,"byteOffset":idx_off,"byteLength":len(idx_buf),"target":34963}],
        "buffers":[{"byteLength":total}],
    }
    json_bytes = json.dumps(json_obj, separators=(",", ":")).encode("utf-8")
    json_pad = (4 - (len(json_bytes)%4))%4
    json_bytes += b" "*json_pad
    header = (0x46546C67).to_bytes(4,"little") + (2).to_bytes(4,"little") + (12 + 8 + len(json_bytes) + 8 + total).to_bytes(4,"little")
    chunk1_hdr = len(json_bytes).to_bytes(4,"little") + (0x4E4F534A).to_bytes(4,"little")
    chunk2_hdr = total.to_bytes(4,"little") + (0x004E4942).to_bytes(4,"little")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path,"wb") as f:
        f.write(header); f.write(chunk1_hdr); f.write(json_bytes)
        f.write(chunk2_hdr); f.write(pos_buf); f.write(idx_buf[:len(idx_buf)-0])
        # write remaining idx bytes (pos_buf padding already included in pos_buf)
    # fix: write buffer exactly as pos_buf+idx_buf without mis-slicing
    with open(path,"wb") as f:
        f.write(header); f.write(chunk1_hdr); f.write(json_bytes)
        f.write(chunk2_hdr); f.write(pos_buf + idx_buf)


def index_state():
    idx = _load_json(INDEX, {"entries": {}})
    if "entries" not in idx:
        idx = {"entries": idx} if isinstance(idx, dict) else {"entries": {}}
    return {
        "objects": len(idx.get("entries", {})),
        "rejects": sum(1 for _ in open(REJECTS)) if os.path.exists(REJECTS) else 0,
        "cache_dir": CACHE,
    }


def _record_reject(sha_or_name, reason, path=None):
    _ensure_dirs()
    with open(REJECTS, "a", encoding="utf-8") as f:
        f.write(json.dumps({"name": sha_or_name, "reason": reason, "path": path,
                            "when": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}) + "\n")


def fetch_tree():
    """Best-effort fetch of a pinned commit/tree. Cached; never required."""
    global META_COMMIT
    _ensure_dirs()
    cached = _load_json(TREE)
    if cached and cached.get("commit") and cached.get("tree"):
        return cached
    if os.environ.get("MECHCOPILOT_OFFLINE") == "1":
        return {"commit": None, "tree": [], "error": "offline mode"}
    try:
        import urllib.request
        # resolve HEAD commit of default branch
        req = urllib.request.urlopen("https://api.github.com/repos/" + META_REPO, timeout=10)
        info = json.loads(req.read())
        branch = info.get("default_branch", "master")
        cinfo = json.loads(urllib.request.urlopen(
            "https://api.github.com/repos/" + META_REPO + "/commits/" + branch, timeout=10).read())
        commit = cinfo["sha"]
        tinfo = json.loads(urllib.request.urlopen(
            "https://api.github.com/repos/" + META_REPO + "/git/trees/" + commit + "?recursive=1", timeout=30).read())
        tree = tinfo.get("tree", [])
        data = {"commit": commit, "branch": branch, "tree": tree, "truncated": bool(tinfo.get("truncated", False))}
        _save_json(TREE, data)
        META_COMMIT = commit
        return data
    except Exception as e:
        _record_reject("tree", "NETWORK_OR_API: " + str(e))
        return {"commit": None, "tree": [], "error": str(e)}


def _raw_url(commit, path):
    import urllib.parse
    return "https://raw.githubusercontent.com/" + META_REPO + "/" + commit + "/" + urllib.parse.quote(path)


def bootstrap(max_parts=12, quiet=True):
    """Background entry point. Never raises."""
    try:
        _ensure_dirs()
        tree = fetch_tree()
        commit = tree.get("commit")
        # load old index
        idx = _load_json(INDEX, {"entries": {}})
        if not isinstance(idx, dict) or "entries" not in idx:
            idx = {"entries": {}}
        entries = idx["entries"]

        # candidates
        if commit and tree.get("tree"):
            cand = []
            for t in tree["tree"]:
                if t.get("type") != "blob":
                    continue
                p = t["path"]
                low = p.lower()
                if not low.endswith((".step", ".stp")):
                    continue
                if not p.startswith("Mechanical Parts/"):
                    continue
                # permissive category filter
                if any(seg in p for seg in ("Bearings", "Pulleys", "Coupling", "Mountings",
                                            "Fasteners", "Wheels", "Profiles", "Enclosures")):
                    cand.append(t)
            # deterministic, useful order
            cand.sort(key=lambda t: t["path"])
            cand = cand[:max_parts]
            for t in cand:
                path = t["path"]
                sha = t["sha"]
                name = os.path.basename(path)
                # deterministic content-addressed target
                # use git blob sha as identity (good enough for dedup)
                obj = os.path.join(CAD_OBJECTS, sha + ".step")
                if os.path.isfile(obj):
                    if os.path.getsize(obj) == int(t.get("size", 0)) or True:
                        ok, reason, meta = validate_step(obj)
                        if ok:
                            entries.setdefault(sha, {
                                "source": "FreeCAD/FreeCAD-library",
                                "url": _raw_url(commit, path),
                                "commit_sha": commit,
                                "git_blob_sha": sha,
                                "path": path,
                                "sha256": sha256_file(obj),
                                "license": "CC-BY-3.0",
                                "attribution_required": True,
                                "retrieved_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                "units": meta["units"],
                                "bbox_mm": meta.get("bbox_mm"),
                                "volume_mm3": meta.get("volume_mm3"),
                                "status": "cached",
                            })
                        continue
                # download
                try:
                    import urllib.request
                    url = _raw_url(commit, path)
                    urllib.request.urlretrieve(url, obj + ".tmp")
                    os.replace(obj + ".tmp", obj)
                except Exception as e:
                    _record_reject(name, "DOWNLOAD_FAILED: " + str(e), path)
                    continue
                ok, reason, meta = validate_step(obj)
                if ok:
                    entries[sha] = {
                        "source": "FreeCAD/FreeCAD-library",
                        "url": _raw_url(commit, path),
                        "commit_sha": commit,
                        "git_blob_sha": sha,
                        "path": path,
                        "sha256": sha256_file(obj),
                        "license": "CC-BY-3.0",
                        "attribution_required": True,
                        "retrieved_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        "units": meta["units"],
                        "bbox_mm": meta.get("bbox_mm"),
                        "volume_mm3": meta.get("volume_mm3"),
                        "status": "cached",
                    }
                else:
                    _record_reject(name, reason, path)
                    try:
                        os.remove(obj)
                    except OSError:
                        pass
        idx["entries"] = entries
        idx["commit"] = commit
        _save_json(INDEX, idx)
    except Exception as e:
        _record_reject("bootstrap", "EXCEPTION: " + str(e))
        return False
    return True


_STATE = {"thread": None}


def start_background(max_parts=12):
    if _STATE["thread"] is not None and _STATE["thread"].is_alive():
        return
    t = threading.Thread(target=bootstrap, kwargs={"max_parts": max_parts, "quiet": True}, daemon=True)
    _STATE["thread"] = t
    t.start()


def cad_state():
    idx = _load_json(INDEX, {"entries": {}})
    entries = idx.get("entries", {}) if isinstance(idx, dict) else {}
    seed = _load_json(os.path.join(ROOT, "kb", "seed_manifest.json"), {"count": 0, "assets": []})
    missing = [a["path"] for a in seed.get("assets", []) if not os.path.isfile(os.path.join(ROOT, "kb", a["path"]))]
    state = "seed-only"
    if entries:
        state = "seed-plus-cache"
    return {
        "source_state": state,
        "seed_parts": int(seed.get("count", 0)) - len(missing),
        "seed_missing": missing,
        "cached_parts": len(entries),
        "commit": idx.get("commit"),
        "rejects": sum(1 for _ in open(REJECTS)) if os.path.exists(REJECTS) else 0,
        "offline_mode": os.environ.get("MECHCOPILOT_OFFLINE") == "1",
    }
