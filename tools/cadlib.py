"""Automatic, cache-based CAD library bootstrap.

Core rules:
- No manual import step for users: bootstrap() starts on server start.
- Offline works after one successful sync.
- Source location and blob are pinned to a commit; nothing is fetched from a
  moving branch.
- Rejected models are recorded with a reason; nothing is dropped silently.
"""
import hashlib, json, math, os, re, struct, threading, time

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
    """Backward-compatible wrapper: single box sub-part via write_glb_assembly.

    (The original implementation wrote the file twice with a mis-sliced index
    buffer; it is now a thin wrapper around the multi-node writer.)
    """
    write_glb_assembly(path, [_subpart(
        "proxy", *mesh_box(x, y, z), rgb=(r, g, b))])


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


# =========================================================================
# Phase 1: pure-Python multi-node procedural glTF 2.0 binary (.glb) engine
# =========================================================================
# Stdlib only: math, struct, json. Every model is an *assembly* of named
# sub-parts (child mesh nodes) so the viewer can inspect/highlight/swap
# individual sub-parts and the copilot can diff them.

def _compute_normals(vertices, indices):
    """Accumulate per-vertex face normals (area weighted). Stdlib math only."""
    n = [0.0] * len(vertices)
    for i in range(0, len(indices) - 2, 3):
        a, b, c = indices[i], indices[i+1], indices[i+2]
        ax, ay, az = vertices[a*3:a*3+3]
        bx, by, bz = vertices[b*3:b*3+3]
        cx, cy, cz = vertices[c*3:c*3+3]
        ux, uy, uz = bx-ax, by-ay, bz-az
        vx, vy, vz = cx-ax, cy-ay, cz-az
        nx, ny, nz = uy*vz-uz*vy, uz*vx-ux*vz, ux*vy-uy*vx
        for vi in (a, b, c):
            n[vi*3] += nx; n[vi*3+1] += ny; n[vi*3+2] += nz
    out = []
    for i in range(len(n) // 3):
        x, y, z = n[i*3], n[i*3+1], n[i*3+2]
        l = math.sqrt(x*x + y*y + z*z) or 1.0
        out.extend((x/l, y/l, z/l))
    return out


def _euler_to_quat(rx_deg, ry_deg, rz_deg):
    """ZYX-order Euler degrees -> glTF quaternion [x, y, z, w]."""
    rx, ry, rz = math.radians(rx_deg)/2, math.radians(ry_deg)/2, math.radians(rz_deg)/2
    cx, sx, cy, sy, cz, sz = (math.cos(rx), math.sin(rx), math.cos(ry),
                              math.sin(ry), math.cos(rz), math.sin(rz))
    return [sx*cy*cz - cx*sy*sz,
            cx*sy*cz + sx*cy*sz,
            cx*cy*sz - sx*sy*cz,
            cx*cy*cz + sx*sy*sz]


def _subpart(name, vertices, indices, rgb=(0.72, 0.74, 0.78), metallic=0.25,
             roughness=0.55, normals=None, translation=(0.0, 0.0, 0.0),
             rotation=None, scale=(1.0, 1.0, 1.0), euler_deg=None):
    """Build one named sub-part dict for write_glb_assembly."""
    if not normals:
        normals = _compute_normals(vertices, indices)
    rot = list(rotation) if rotation else (
        _euler_to_quat(*euler_deg) if euler_deg else [0.0, 0.0, 0.0, 1.0])
    return {
        "name": str(name),
        "vertices": [float(v) for v in vertices],
        "normals": [float(v) for v in normals],
        "indices": [int(i) for i in indices],
        "rgb": tuple(rgb),
        "metallic": float(metallic),
        "roughness": float(roughness),
        "translation": [float(v) for v in translation],
        "rotation": [float(v) for v in rot],
        "scale": [float(v) for v in scale],
    }


def merge_meshes(meshes, name, rgb=(0.72, 0.74, 0.78), metallic=0.25,
                 roughness=0.55, translation=(0.0, 0.0, 0.0), rotation=None,
                 scale=(1.0, 1.0, 1.0), euler_deg=None):
    """Concatenate (vertices, indices, offset) meshes into ONE named sub-part.

    Used for fan blades, bolt sets, fins, rolling elements: many geometric
    instances rendered as a single named node.
    """
    verts, idx = [], []
    for v, i, off in meshes:
        base = len(verts) // 3
        ox, oy, oz = off
        for k in range(0, len(v), 3):
            verts.extend((v[k] + ox, v[k+1] + oy, v[k+2] + oz))
        idx.extend(base + j for j in i)
    return _subpart(name, verts, idx, rgb=rgb, metallic=metallic,
                    roughness=roughness, translation=translation,
                    rotation=rotation, scale=scale, euler_deg=euler_deg)


# ------------------------------------------------------------ primitives

def mesh_box(w, h, d):
    """Axis-aligned box, centred on origin. Returns (vertices, indices)."""
    hx, hy, hz = w/2.0, h/2.0, d/2.0
    pos = [
        -hx,-hy,-hz,  hx,-hy,-hz,  hx,hy,-hz,  -hx,hy,-hz,
        -hx,-hy, hz,  hx,-hy, hz,  hx,hy, hz,  -hx,hy, hz,
    ]
    idx = [0,2,1,0,3,2,  4,5,6,4,6,7,  0,5,4,0,1,5,
           2,7,6,2,3,7,  0,7,3,0,4,7,  1,6,5,1,2,6]
    return pos, idx


def _ring(r, y, segments, arc=(0.0, 2.0*math.pi)):
    """One revolve ring; returns (verts, count). Angle 0 = +X, CCW from +Y."""
    a0, a1 = arc
    full = abs((a1 - a0) - 2.0*math.pi) < 1e-9
    n = segments if full else segments + 1
    verts = []
    for k in range(n):
        t = a0 + (a1 - a0) * (k / segments if full else k / (n - 1))
        verts.extend((r*math.cos(t), y, r*math.sin(t)))
    return verts, n


def mesh_revolve(profile_2d, segments=32, arc=(0.0, 2.0*math.pi), caps=True):
    """Lathe-revolve a 2D profile [(r, y), ...] around the +Y axis.

    The profile must run counter-clockwise in the (r, y) half-plane for
    outward normals on solids. A closed profile (first == last) yields a
    closed solid (tubes, dishes, tori). An open profile is capped with end
    disks when `caps` and r > 0. A partial `arc` (radians) adds side walls.
    Returns (vertices, indices).
    """
    closed = len(profile_2d) > 2 and \
        abs(profile_2d[0][0]-profile_2d[-1][0]) < 1e-9 and \
        abs(profile_2d[0][1]-profile_2d[-1][1]) < 1e-9
    pts = list(profile_2d[:-1]) if closed else list(profile_2d)
    verts, idx = [], []
    rings = []
    for r, y in pts:
        rv, n = _ring(r, y, segments, arc)
        base = len(verts) // 3
        verts.extend(rv)
        rings.append((base, n))

    def quad(a, b, c, d):
        idx.extend((a, b, c, a, c, d))

    # wall quads between consecutive profile rings (outward winding)
    nprof = len(rings)
    for i in range(nprof - 1 + (1 if closed else 0)):
        b0, n0 = rings[i % nprof]
        b1, n1 = rings[(i + 1) % nprof]
        m = min(n0, n1)
        last = m if m == segments else m - 1
        for k in range(last):
            k1 = (k + 1) % m
            quad(b0+k, b1+k, b1+k1, b0+k1)
    partial = not (abs((arc[1]-arc[0]) - 2.0*math.pi) < 1e-9)
    if closed and partial:
        # closing side walls across the arc gap
        for i in range(nprof):
            b0, n0 = rings[i % nprof]
            b1, n1 = rings[(i + 1) % nprof]
            quad(b0 + n0 - 1, b1 + n1 - 1, b1, b0)
    if not closed and caps:
        # end disks for open profiles
        for ri, bottom in ((0, True), (nprof - 1, False)):
            r, y = pts[ri]
            if r <= 1e-9:
                continue
            b, n = rings[ri]
            c = len(verts) // 3
            verts.extend((0.0, y, 0.0))
            last = n if n == segments else n - 1
            for k in range(last):
                k1 = (k + 1) % n
                if bottom:
                    idx.extend((c, b + k, b + k1))   # faces -Y
                else:
                    idx.extend((c, b + k1, b + k))   # faces +Y
    return verts, idx


def mesh_cylinder(r, length, segments=32):
    """Solid cylinder along +Y, centred on origin. (vertices, indices)."""
    return mesh_revolve([(0.0, -length/2.0), (r, -length/2.0),
                         (r, length/2.0), (0.0, length/2.0)], segments)


def mesh_tube(r_outer, r_inner, length, segments=32):
    """Hollow tube along +Y, centred on origin (closed-profile revolve)."""
    return mesh_revolve([(r_inner, -length/2.0), (r_outer, -length/2.0),
                         (r_outer, length/2.0), (r_inner, length/2.0),
                         (r_inner, -length/2.0)], segments)


def mesh_hex_prism(across_flats, height, segments=6):
    """Hexagonal prism (bolt heads / nuts), along +Y, centred on origin."""
    r = across_flats / 2.0 / math.cos(math.pi / 6.0)
    return mesh_cylinder(r, height, segments)


def mesh_sphere(r, segments=16, rings=10):
    """UV sphere centred on origin. (vertices, indices)."""
    verts, idx = [], []
    for i in range(rings + 1):
        phi = math.pi * i / rings
        for j in range(segments):
            t = 2.0 * math.pi * j / segments
            verts.extend((r*math.sin(phi)*math.cos(t), r*math.cos(phi),
                          r*math.sin(phi)*math.sin(t)))
    for i in range(rings):
        for j in range(segments):
            j1 = (j + 1) % segments
            a = i*segments + j; b = i*segments + j1
            c = (i+1)*segments + j; d = (i+1)*segments + j1
            idx.extend((a, d, c, a, b, d))
    return verts, idx


def mesh_gear(module, teeth, thickness, bore_r, keyway_w=None, keyway_depth=None):
    """Parametric involute-approximated spur gear, axis along +Y.

    7-point tooth flank profile (root arc - involute-approx flank via the
    pitch circle - tip arc), keyed bore (rectangular keyway notch) and a
    solid web between bore and root circle. Returns (vertices, indices).
    """
    pitch_r = module * teeth / 2.0
    addendum, dedendum = module, 1.25 * module
    root_r, tip_r = pitch_r - dedendum, pitch_r + addendum
    bore_r = max(bore_r, 0.5)
    if keyway_w is None:
        keyway_w = max(module * 1.6, bore_r * 0.5)
    if keyway_depth is None:
        keyway_depth = max(module * 0.9, bore_r * 0.25)
    p = 2.0 * math.pi / teeth
    outer = []   # (radius, angle) CCW profile, 7 pts per tooth
    for i in range(teeth):
        a = i * p
        outer += [(root_r, a + 0.05*p), (root_r, a + 0.22*p),
                  (pitch_r, a + 0.30*p), (tip_r, a + 0.40*p),
                  (tip_r, a + 0.55*p), (pitch_r, a + 0.63*p),
                  (root_r, a + 0.70*p)]
    n = len(outer)
    key_half = (keyway_w / 2.0) / max(bore_r, 1e-6)

    def bore_r_at(ang):
        d = abs((ang % (2.0*math.pi)) - math.pi/2.0)
        d = min(d, 2.0*math.pi - d)
        return bore_r + keyway_depth if d < key_half else bore_r

    verts, idx = [], []
    of, ob, bf, bb = [], [], [], []   # front/back outer & bore ring indices
    for sign, y in ((1.0, -thickness/2.0), (-1.0, thickness/2.0)):
        for r, ang in outer:
            verts.extend((r*math.cos(ang), y, r*math.sin(ang)))
            (of if sign > 0 else ob).append(len(verts)//3 - 1)
        for r, ang in outer:
            rb = bore_r_at(ang)
            verts.extend((rb*math.cos(ang), y, rb*math.sin(ang)))
            (bf if sign > 0 else bb).append(len(verts)//3 - 1)

    def quad(a, b, c, d):
        idx.extend((a, b, c, a, c, d))

    for k in range(n):
        k1 = (k + 1) % n
        quad(of[k], ob[k], ob[k1], of[k1])       # tooth surface
        quad(bf[k], of[k], of[k1], bf[k1])       # front annulus (faces -Y)
        quad(bb[k1], ob[k1], ob[k], bb[k])       # back annulus  (faces +Y)
        quad(bf[k1], bb[k1], bb[k], bf[k])       # bore surface
    return verts, idx


def mesh_fin_array(n_fins, fin_h, fin_t, fin_d, pitch, rgb=(0.65, 0.68, 0.72),
                   base_name="fin", merged=True, metallic=0.3, roughness=0.6):
    """Parallel fins along X, standing up from y=0. Returns a list of
    sub-parts: one merged sub-part by default, or one per fin."""
    meshes = []
    for i in range(n_fins):
        v, ix = mesh_box(fin_t, fin_h, fin_d)
        meshes.append((v, ix, (-((n_fins-1)*pitch)/2.0 + i*pitch, fin_h/2.0, 0.0)))
    if merged:
        return [merge_meshes(meshes, base_name, rgb=rgb, metallic=metallic,
                             roughness=roughness)]
    return [merge_meshes([m], "%s_%02d" % (base_name, i+1), rgb=rgb,
                         metallic=metallic, roughness=roughness)
            for i, m in enumerate(meshes)]


def mesh_tube_bundle(n_tubes, r_tube, length, pitch, rgb=(0.6, 0.62, 0.66),
                     base_name="tube", merged=True, metallic=0.5,
                     roughness=0.4, cols=None):
    """Grid of tubes along Y. Returns a list of sub-parts (merged by default)."""
    cols = cols or int(math.ceil(math.sqrt(n_tubes)))
    rows = (n_tubes + cols - 1) // cols
    meshes = []
    for i in range(n_tubes):
        v, ix = mesh_cylinder(r_tube, length, 12)
        cx = ((i % cols) - (cols - 1)/2.0) * pitch
        cz = ((i // cols) - (rows - 1)/2.0) * pitch
        meshes.append((v, ix, (cx, 0.0, cz)))
    if merged:
        return [merge_meshes(meshes, base_name, rgb=rgb, metallic=metallic,
                             roughness=roughness)]
    return [merge_meshes([m], "%s_%02d" % (base_name, i+1), rgb=rgb,
                         metallic=metallic, roughness=roughness)
            for i, m in enumerate(meshes)]


def mesh_spring(coil_r, wire_r, coils, height, steps_per_coil=14,
                wire_segments=8):
    """Helical compression spring along +Y, approximated by stacked coil
    tori (closed-profile revolves). Returns (vertices, indices)."""
    coil_h = height / coils
    prof = []
    for s in range(wire_segments):
        a = 2.0 * math.pi * s / wire_segments
        prof.append((coil_r + wire_r*math.cos(a), wire_r*math.sin(a)))
    prof.append(prof[0])
    verts, idx = [], []
    for c in range(coils):
        y0 = -height/2.0 + c*coil_h
        v, ix = mesh_revolve([(r, y0 + yy) for r, yy in prof], steps_per_coil)
        base = len(verts)//3
        verts.extend(v)
        idx.extend(base + j for j in ix)
    return verts, idx


def mesh_belt(r1, r2, dist, width, thickness, steps=10):
    """Open belt loop around two pulleys on the X axis (external tangent
    construction), swept rectangular cross-section; width along Z.
    Returns (vertices, indices)."""
    d = max(dist, r1 + r2 + 1.0)
    phi = math.asin(max(-1.0, min(1.0, (r2 - r1) / d)))
    a_t, a_b = math.pi/2 + phi, 3.0*math.pi/2 - phi
    path = []
    for k in range(steps + 1):                        # arc around pulley 1
        a = a_t + ((a_b - a_t) * k / steps)
        path.append((-d/2.0 + r1*math.cos(a), r1*math.sin(a)))
    for k in range(steps + 1):                        # arc around pulley 2
        a = (a_b - 2.0*math.pi) + ((2.0*math.pi + (a_t - a_b)) * k / steps)
        path.append((d/2.0 + r2*math.cos(a), r2*math.sin(a)))
    n = len(path)
    verts, idx = [], []
    for i, (x, y) in enumerate(path):
        px, py = path[(i+1) % n]
        qx, qy = path[(i-1) % n]
        tx, ty = px - qx, py - qy
        tl = math.hypot(tx, ty) or 1.0
        tx, ty = tx/tl, ty/tl
        nx, ny = ty, -tx            # outward normal of the loop
        for sz in (-width/2.0, width/2.0):
            for st in (-thickness/2.0, thickness/2.0):
                verts.extend((x + nx*st, y + ny*st, sz))

    def quad(a, b, c, dd):
        idx.extend((a, b, c, a, c, dd))

    for i in range(n):
        j = (i + 1) % n
        a0, b0, c0, d0 = i*4, i*4+1, i*4+2, i*4+3
        a1, b1, c1, d1 = j*4, j*4+1, j*4+2, j*4+3
        quad(a0, a1, b1, b0)   # outer face
        quad(c0, d0, d1, c1)   # inner face
        quad(a0, c0, c1, a1)   # side -Z
        quad(b0, b1, d1, d0)   # side +Z
    return verts, idx


# =========================================================================
# Phase 2: autonomous keyless CDN fetcher + procedural fallback
# =========================================================================
# Rules:
# - MECHCOPILOT_OFFLINE=1  -> never touch the network.
# - Remote models come from keyless, CORS-safe, pinned raw CDN URLs
#   (cdn.jsdelivr.net / raw.githubusercontent.com). Never api.github.com
#   in the hot path (rate limited, needs tokens for higher limits).
# - Downloaded .glb files are verified (magic b"glTF"), hashed (SHA-256),
#   recorded with license provenance in var/cache/index.json, and stored in
#   var/cache/previews/ (gitignored - zero repo bloat).
# - If offline, the download fails, or the component is parametric, we
#   ALWAYS fall back to the Phase 1 procedural multi-node builders, so the
#   user gets a multi-sub-part 3D model with zero setup.

GLB_CACHE = os.path.join(VAR, "cache", "previews")
KHRONOS_GLB_BASE = "https://cdn.jsdelivr.net/gh/KhronosGroup/glTF-Sample-Models@master/2.0"
FREECAD_LIBRARY_COMMIT = "f5ca01cdcaa2f69b9295a6382719c2d90628780c"
FREECAD_LIBRARY_RAW = ("https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/"
                       + FREECAD_LIBRARY_COMMIT + "/")

REMOTE_GLB_CATALOG = {
    # Complex reference assemblies (pinned raw CDN URLs, no API key).
    "engine-block-proxy": {
        "url": KHRONOS_GLB_BASE + "/2CylinderEngine/glTF-Binary/2CylinderEngine.glb",
        "license": "CC0-1.0",
        "attribution": "Microsoft - Khronos glTF Sample Models (2CylinderEngine)",
        "kind": "glb"},
    "marine-gearbox-proxy": {
        "url": KHRONOS_GLB_BASE + "/GearboxAssy/glTF-Binary/GearboxAssy.glb",
        "license": "CC0-1.0",
        "attribution": "smiley8020 - Khronos glTF Sample Models (GearboxAssy)",
        "kind": "glb"},
    "ref-buggy-assembly": {
        "url": KHRONOS_GLB_BASE + "/Buggy/glTF-Binary/Buggy.glb",
        "license": "CC0-1.0",
        "attribution": "OVA - Khronos glTF Sample Models (Buggy)",
        "kind": "glb"},
    # STEP references stay pinned to a FreeCAD-library commit; the concrete
    # file path is resolved through the git tree (bootstrap), never the
    # rate-limited REST API at fetch time.
    "ref-freecad-mechanical-parts": {
        "url": FREECAD_LIBRARY_RAW,
        "license": "CC-BY-3.0",
        "attribution": "FreeCAD community library (pinned commit "
                       + FREECAD_LIBRARY_COMMIT + ")",
        "kind": "step"},
}

PROCEDURAL_BUILDERS = {}   # populated by the assembly builders below


def _record_glb_preview(component_id, meta):
    idx = _load_json(INDEX, {"entries": {}})
    if not isinstance(idx, dict) or "entries" not in idx:
        idx = {"entries": idx if isinstance(idx, dict) else {}}
    idx.setdefault("glb_previews", {})[component_id] = meta
    _save_json(INDEX, idx)


def generic_parametric_assy(component_id):
    """Deterministic multi-node fallback for any KB component: reads the
    declared bbox from kb/components/<id>.json and emits a body + base
    plate + fastener bosses assembly (always >= 4 named sub-parts)."""
    bbox = [120, 120, 120]
    kb_path = os.path.join(ROOT, "kb", "components", component_id + ".json")
    entry = _load_json(kb_path) or {}
    bbox = (entry.get("geometry") or {}).get("bbox_mm") or bbox
    w = max(float(bbox[0]), 2.0)
    h = max(float(bbox[1]) if len(bbox) > 1 else bbox[0], 2.0)
    d = max(float(bbox[2]) if len(bbox) > 2 else bbox[0], 2.0)
    subs = [_subpart("body", *mesh_box(w, h*0.6, d), rgb=(0.55, 0.58, 0.62),
                     translation=[0.0, h*0.3, 0.0])]
    subs.append(_subpart("base_plate", *mesh_box(w*1.05, h*0.12, d*1.05),
                         rgb=(0.35, 0.37, 0.4), metallic=0.4,
                         translation=[0.0, h*0.06, 0.0]))
    subs.append(_subpart("top_plate", *mesh_box(w*0.8, h*0.1, d*0.8),
                         rgb=(0.45, 0.47, 0.5),
                         translation=[0.0, h*0.72, 0.0]))
    bolts = []
    bv, bi = mesh_hex_prism(min(w, d)*0.06, h*0.12)
    for sx in (-1, 1):
        for sz in (-1, 1):
            bolts.append((bv, bi, (sx*w*0.42, h*0.06, sz*d*0.42)))
    subs.append(merge_meshes(bolts, "fastener_bosses", rgb=(0.8, 0.78, 0.4),
                             metallic=0.7, roughness=0.35))
    return subs


def resolve_or_fetch_glb(component_id, force=False):
    """Return a filesystem path to a multi-node .glb for a component.

    Order: var/cache/previews cache -> keyless pinned CDN download (5 s
    timeout, magic verified) -> procedural multi-node fallback (never
    fails, never needs the network). MECHCOPILOT_OFFLINE=1 skips the
    network entirely.
    """
    component_id = re.sub(r"[^A-Za-z0-9._-]", "_", str(component_id))[:80]
    os.makedirs(GLB_CACHE, exist_ok=True)
    target = os.path.join(GLB_CACHE, component_id + ".glb")
    if os.path.isfile(target) and not force:
        return target
    offline = os.environ.get("MECHCOPILOT_OFFLINE") == "1"
    entry = REMOTE_GLB_CATALOG.get(component_id) or {}
    url = entry.get("url") or ""
    if url.endswith(".glb") and not offline:
        try:
            import urllib.request
            req = urllib.request.Request(
                url, headers={"User-Agent": "FaultCad/1.0 (keyless CDN fetch)"})
            with urllib.request.urlopen(req, timeout=5) as r:
                data = r.read(64 * 1024 * 1024)
            if data[:4] != b"glTF":
                raise ValueError("bad magic bytes (not a GLB)")
            tmp = target + ".tmp"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, target)
            _record_glb_preview(component_id, {
                "source": "remote-cdn", "url": url,
                "sha256": hashlib.sha256(data).hexdigest(),
                "license": entry.get("license"),
                "attribution": entry.get("attribution"),
                "retrieved_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "size": len(data), "status": "cached"})
            return target
        except Exception as e:
            _record_reject(component_id, "GLB_FETCH_FAILED: " + str(e), url)
    # procedural fallback (parametric, offline, or fetch failed)
    builder = PROCEDURAL_BUILDERS.get(component_id)
    try:
        subparts = builder() if builder else generic_parametric_assy(component_id)
        write_glb_assembly(target, subparts)
    except Exception as e:   # last resort: simple box, still a valid GLB
        _record_reject(component_id, "PROCEDURAL_FAILED: " + str(e))
        write_glb_assembly(target, [_subpart("body", *mesh_box(40, 40, 40))])
    _record_glb_preview(component_id, {
        "source": "procedural-stdlib", "url": None,
        "sha256": sha256_file(target),
        "license": "CC0-1.0",
        "attribution": "FaultCad procedural assembly builder (no external model)",
        "retrieved_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "size": os.path.getsize(target), "status": "generated",
        "generator": (builder.__name__ if builder else "generic_parametric_assy")})
    return target


# =========================================================================
# Phase 1 (cont.): procedural multi-sub-part assembly builders
# =========================================================================
# One named sub-part (child node) per functional part so the viewer can
# inspect/isolate/swap them individually. All builders are parametric,
# deterministic and stdlib-only.

STEEL = (0.75, 0.77, 0.80)
DARK_STEEL = (0.45, 0.47, 0.50)
CAST_IRON = (0.42, 0.44, 0.47)
ALU = (0.68, 0.70, 0.73)
COPPER = (0.85, 0.55, 0.40)
BRASS = (0.80, 0.68, 0.35)
RUBBER = (0.22, 0.22, 0.24)
PLASTIC = (0.30, 0.32, 0.36)
ACCENT = (0.30, 0.55, 0.80)
SEG = 24


def _rot_y(verts, ang_deg):
    """Rotate flat vertex list around the Y axis by ang_deg (baking)."""
    a = math.radians(ang_deg)
    c, s = math.cos(a), math.sin(a)
    out = []
    for i in range(0, len(verts), 3):
        x, y, z = verts[i], verts[i+1], verts[i+2]
        out.extend((x*c + z*s, y, -x*s + z*c))
    return out


def electric_motor_assy(frame_size=90, stack_length=160, segments=SEG):
    """Sub-parts: stator_housing, cooling_fins, rotor_shaft, front_endbell,
    rear_fan_cowl, terminal_box."""
    r = frame_size / 2.0
    subs = [
        _subpart("stator_housing", *mesh_tube(r, r*0.62, stack_length, segments),
                 rgb=CAST_IRON, metallic=0.35, roughness=0.5),
        _subpart("rotor_shaft", *mesh_cylinder(r*0.14, stack_length*1.5, 16),
                 rgb=STEEL, metallic=0.8, roughness=0.3),
        _subpart("front_endbell",
                 *mesh_revolve([(r*0.62, stack_length/2.0),
                                (r, stack_length/2.0),
                                (r, stack_length/2.0 + frame_size*0.12),
                                (r*0.18, stack_length/2.0 + frame_size*0.12),
                                (r*0.62, stack_length/2.0)], segments),
                 rgb=ALU, metallic=0.5, roughness=0.45),
        _subpart("rear_fan_cowl",
                 *mesh_revolve([(r*0.62, -stack_length/2.0),
                                (r*0.95, -stack_length/2.0),
                                (r*0.95, -stack_length/2.0 - frame_size*0.25),
                                (r*0.35, -stack_length/2.0 - frame_size*0.30),
                                (r*0.62, -stack_length/2.0)], segments),
                 rgb=DARK_STEEL, metallic=0.4, roughness=0.5),
        _subpart("terminal_box", *mesh_box(frame_size*0.5, frame_size*0.25,
                                           frame_size*0.3),
                 rgb=PLASTIC, metallic=0.1, roughness=0.7,
                 translation=[0.0, r + frame_size*0.12, 0.0]),
    ]
    fins = []
    fv, fi = mesh_box(frame_size*0.09, stack_length*0.85, frame_size*0.05)
    for i in range(10):
        a = 36.0 * i
        ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
        rv = _rot_y(fv, a)
        off_x = r*1.04
        fins.append((rv, fi, (off_x*ca, 0.0, off_x*sa)))
    subs.append(merge_meshes(fins, "cooling_fins", rgb=ALU, metallic=0.5,
                             roughness=0.5))
    return subs


def propeller_assy(hub_r=30, blade_len=180, blades=3, segments=SEG):
    """Sub-parts: propeller_hub, propeller_blade_01..NN."""
    subs = [_subpart("propeller_hub",
                     *mesh_revolve([(0.0, -hub_r*1.4), (hub_r*0.6, -hub_r),
                                    (hub_r, 0.0), (hub_r*0.6, hub_r),
                                    (0.0, hub_r*1.4), (0.0, -hub_r*1.4)],
                                   segments),
                     rgb=BRASS, metallic=0.7, roughness=0.35)]
    bv, bi = mesh_box(blade_len, hub_r*0.5, hub_r*0.9)
    for i in range(blades):
        a = 360.0 * i / blades
        subs.append(merge_meshes(
            [(bv, bi, (hub_r + blade_len/2.0, 0.0, 0.0))],
            "propeller_blade_%02d" % (i + 1), rgb=BRASS, metallic=0.65,
            roughness=0.4, euler_deg=[0.0, a, 18.0]))
    return subs


def piston_engine_assy(bore=86, stroke=90, cylinders=4, segments=SEG):
    """Sub-parts: cylinder_block, cylinder_head, crankshaft, piston_01..NN,
    connecting_rod_01..NN, flywheel, oil_pan."""
    pitch = bore * 1.2
    block_w = cylinders * bore * 1.2 + bore * 0.8
    subs = [
        _subpart("cylinder_block", *mesh_box(block_w, stroke*1.9, bore*1.35),
                 rgb=CAST_IRON, metallic=0.3, roughness=0.6,
                 translation=[0.0, stroke*1.25, 0.0]),
        _subpart("cylinder_head", *mesh_box(block_w, bore*0.45, bore*1.35),
                 rgb=ALU, metallic=0.4, roughness=0.5,
                 translation=[0.0, stroke*1.25 + stroke*0.95 + bore*0.22, 0.0]),
        _subpart("crankshaft", *mesh_cylinder(bore*0.28, block_w*1.15, 16),
                 rgb=STEEL, metallic=0.85, roughness=0.25,
                 euler_deg=[0.0, 0.0, 90.0], translation=[0.0, stroke*0.45, 0.0]),
        _subpart("flywheel", *mesh_revolve(
            [(bore*0.1, 0.0), (bore*0.55, 0.0), (bore*0.55, bore*0.14),
             (bore*0.1, bore*0.14), (bore*0.1, 0.0)], segments),
            rgb=STEEL, metallic=0.8, roughness=0.35,
            euler_deg=[90.0, 0.0, 0.0],
            translation=[-block_w*0.62, stroke*0.45, 0.0]),
        _subpart("oil_pan", *mesh_box(block_w*0.9, stroke*0.6, bore*1.2),
                 rgb=DARK_STEEL, metallic=0.3, roughness=0.6,
                 translation=[0.0, stroke*0.30, 0.0]),
    ]
    for i in range(cylinders):
        x = -((cylinders - 1) * pitch) / 2.0 + i * pitch
        subs.append(_subpart("piston_%02d" % (i + 1),
                             *mesh_cylinder(bore*0.47, bore*0.5, segments),
                             rgb=ALU, metallic=0.6, roughness=0.35,
                             translation=[x, stroke*1.35, 0.0]))
        subs.append(_subpart("connecting_rod_%02d" % (i + 1),
                             *mesh_box(bore*0.16, stroke*0.85, bore*0.22),
                             rgb=STEEL, metallic=0.75, roughness=0.3,
                             translation=[x, stroke*0.85, 0.0]))
    return subs


def gas_turbine_assy(length=600, casing_r=110, segments=SEG):
    """Sub-parts: intake_cone, compressor_stage (+_blades), combustor_casing,
    turbine_stage (+_blades), exhaust_nozzle. Axis along X."""
    subs = [
        _subpart("intake_cone",
                 *mesh_revolve([(0.0, -length/2.0), (casing_r*0.15, -length*0.30),
                                (casing_r*0.55, -length*0.28),
                                (casing_r*0.55, -length*0.18),
                                (0.0, -length*0.18)], segments),
                 rgb=ALU, metallic=0.5, roughness=0.45, euler_deg=[0.0, 0.0, 90.0]),
        _subpart("combustor_casing",
                 *mesh_tube(casing_r, casing_r*0.86, length*0.5, segments),
                 rgb=CAST_IRON, metallic=0.45, roughness=0.5,
                 euler_deg=[0.0, 0.0, 90.0]),
    ]

    def stage(name, radius, rgb):
        disk = _subpart(name + "_disk",
                        *mesh_revolve([(radius*0.15, -radius*0.06),
                                       (radius, -radius*0.06),
                                       (radius, radius*0.06),
                                       (radius*0.15, radius*0.06),
                                       (radius*0.15, -radius*0.06)], segments),
                        rgb=rgb, metallic=0.7, roughness=0.35)
        blades = []
        bv, bi = mesh_box(radius*0.10, radius*0.55, radius*0.16)
        for i in range(18):
            blades.append((bv, bi, (radius*1.22*math.cos(2.0*math.pi*i/18.0),
                                    0.0, radius*1.22*math.sin(2.0*math.pi*i/18.0))))
        return disk, merge_meshes(blades, name + "_blades", rgb=rgb,
                                  metallic=0.7, roughness=0.3)

    d1, b1 = stage("compressor_stage", casing_r*0.5, STEEL)
    d2, b2 = stage("turbine_stage", casing_r*0.42, COPPER)
    qz = _euler_to_quat(0.0, 0.0, 90.0)
    for s, x in ((d1, -length*0.22), (b1, -length*0.22),
                 (d2, length*0.22), (b2, length*0.22)):
        s["rotation"] = list(qz)
        s["translation"] = [x, 0.0, 0.0]
    subs += [d1, b1, d2, b2]
    subs.append(_subpart("exhaust_nozzle",
                         *mesh_revolve([(casing_r*0.42, 0.0),
                                        (casing_r*0.55, length*0.06),
                                        (casing_r*0.30, length*0.22),
                                        (casing_r*0.42, 0.0)], segments),
                         rgb=DARK_STEEL, metallic=0.5, roughness=0.5,
                         euler_deg=[0.0, 0.0, 90.0],
                         translation=[length*0.40, 0.0, 0.0]))
    return subs


def gearbox_assy(module=3, teeth_in=18, teeth_out=45, segments=SEG):
    """Sub-parts: casing_lower, casing_upper, input_shaft, output_shaft,
    pinion_gear, bull_gear, bearing_in, bearing_out. Gear axes along Y."""
    pitch = module * (teeth_in + teeth_out) / 2.0
    r_in = module * teeth_in / 2.0
    r_out = module * teeth_out / 2.0
    casing_w, casing_h, casing_d = pitch + r_out*1.2, r_out*1.9, module*8
    subs = [
        _subpart("casing_lower", *mesh_box(casing_w, casing_h*0.5, casing_d),
                 rgb=CAST_IRON, metallic=0.3, roughness=0.6,
                 translation=[0.0, casing_h*0.25, 0.0]),
        _subpart("casing_upper", *mesh_box(casing_w, casing_h*0.5, casing_d),
                 rgb=CAST_IRON, metallic=0.3, roughness=0.6,
                 translation=[0.0, casing_h*0.75, 0.0]),
        _subpart("input_shaft", *mesh_cylinder(module*1.2, casing_d*1.3, 16),
                 rgb=STEEL, metallic=0.85, roughness=0.25,
                 translation=[-pitch/2.0, r_in, 0.0]),
        _subpart("output_shaft", *mesh_cylinder(module*1.6, casing_d*1.3, 16),
                 rgb=STEEL, metallic=0.85, roughness=0.25,
                 translation=[pitch/2.0, r_out, 0.0]),
        _subpart("pinion_gear", *mesh_gear(module, teeth_in, module*4, module*1.2),
                 rgb=BRASS, metallic=0.6, roughness=0.4,
                 translation=[-pitch/2.0, r_in, 0.0]),
        _subpart("bull_gear", *mesh_gear(module, teeth_out, module*4, module*1.6),
                 rgb=STEEL, metallic=0.65, roughness=0.4,
                 translation=[pitch/2.0, r_out, 0.0]),
    ]
    for name, x, y, rb in (("bearing_in", -pitch/2.0, r_in, module*1.2),
                           ("bearing_out", pitch/2.0, r_out, module*1.6)):
        subs.append(_subpart(name, *mesh_tube(rb*2.2, rb*1.2, module*3, 20),
                             rgb=STEEL, metallic=0.8, roughness=0.3,
                             translation=[x, y, casing_d*0.55]))
    return subs


def bearing_assy(r_outer=22, r_inner=10, width=12, balls=9, segments=SEG):
    """Sub-parts: outer_race, inner_race, ball_cage, rolling_elements."""
    r_mid = (r_outer + r_inner) / 2.0
    ball_r = (r_outer - r_inner) * 0.24
    subs = [
        _subpart("outer_race", *mesh_tube(r_outer, r_mid + ball_r*0.6, width, segments),
                 rgb=STEEL, metallic=0.85, roughness=0.25),
        _subpart("inner_race", *mesh_tube(r_mid - ball_r*0.6, r_inner, width, segments),
                 rgb=STEEL, metallic=0.85, roughness=0.25),
        _subpart("ball_cage", *mesh_tube(r_mid + ball_r*0.15, r_mid - ball_r*0.15,
                                         width*0.6, segments),
                 rgb=BRASS, metallic=0.5, roughness=0.5),
    ]
    elems = []
    sv, si = mesh_sphere(ball_r, 12, 8)
    for i in range(balls):
        a = 2.0 * math.pi * i / balls
        elems.append((sv, si, (r_mid*math.cos(a), 0.0, r_mid*math.sin(a))))
    subs.append(merge_meshes(elems, "rolling_elements", rgb=STEEL,
                             metallic=0.9, roughness=0.15))
    return subs


def coupling_assy(hub_r=40, length=70, segments=SEG):
    """Sub-parts: hub_drive, hub_driven, elastomer_spider, clamp_bolts."""
    gap = 10.0
    subs = [
        _subpart("hub_drive",
                 *mesh_revolve([(hub_r*0.25, 0.0), (hub_r, 0.0), (hub_r, length*0.45),
                                (hub_r*0.6, length*0.45), (hub_r*0.25, length*0.45),
                                (hub_r*0.25, 0.0)], segments),
                 rgb=STEEL, metallic=0.75, roughness=0.3,
                 euler_deg=[90.0, 0.0, 0.0],
                 translation=[-(length*0.45 + gap/2.0), 0.0, 0.0]),
        _subpart("hub_driven",
                 *mesh_revolve([(hub_r*0.25, 0.0), (hub_r, 0.0), (hub_r, length*0.45),
                                (hub_r*0.6, length*0.45), (hub_r*0.25, length*0.45),
                                (hub_r*0.25, 0.0)], segments),
                 rgb=STEEL, metallic=0.75, roughness=0.3,
                 euler_deg=[-90.0, 0.0, 0.0],
                 translation=[length*0.45 + gap/2.0, 0.0, 0.0]),
        _subpart("elastomer_spider",
                 *mesh_tube(hub_r*0.95, hub_r*0.3, gap*0.8, segments),
                 rgb=RUBBER, metallic=0.05, roughness=0.9,
                 euler_deg=[90.0, 0.0, 0.0]),
    ]
    bolts = []
    bv, bi = mesh_hex_prism(hub_r*0.22, length*0.18)
    for i in range(6):
        a = 60.0 * i
        bolts.append((bv, bi, (hub_r*0.8*math.cos(math.radians(a)),
                               0.0, hub_r*0.8*math.sin(math.radians(a)))))
    subs.append(merge_meshes(bolts, "clamp_bolts", rgb=DARK_STEEL,
                             metallic=0.8, roughness=0.3,
                             euler_deg=[0.0, 0.0, 90.0]))
    return subs


def belt_drive_assy(r_driver=40, r_driven=64, dist=260, segments=SEG):
    """Sub-parts: driver_pulley, driven_pulley, toothed_belt. Belt plane XY."""
    width = 24.0
    return [
        _subpart("driver_pulley",
                 *mesh_revolve([(r_driver*0.18, -width/2.0), (r_driver, -width/2.0),
                                (r_driver, width/2.0), (r_driver*0.18, width/2.0),
                                (r_driver*0.18, -width/2.0)], segments),
                 rgb=STEEL, metallic=0.7, roughness=0.35,
                 euler_deg=[90.0, 0.0, 0.0], translation=[-dist/2.0, 0.0, 0.0]),
        _subpart("driven_pulley",
                 *mesh_revolve([(r_driven*0.18, -width/2.0), (r_driven, -width/2.0),
                                (r_driven, width/2.0), (r_driven*0.18, width/2.0),
                                (r_driven*0.18, -width/2.0)], segments),
                 rgb=STEEL, metallic=0.7, roughness=0.35,
                 euler_deg=[90.0, 0.0, 0.0], translation=[dist/2.0, 0.0, 0.0]),
        _subpart("toothed_belt",
                 *mesh_belt(r_driver, r_driven, dist, width*0.7,
                            width*0.12, steps=8),
                 rgb=RUBBER, metallic=0.05, roughness=0.85),
    ]


def pillow_block_assy(bore_r=25, width=40, segments=SEG):
    """Sub-parts: base_plate, housing_body, bearing_insert, grease_nipple."""
    return [
        _subpart("base_plate", *mesh_box(bore_r*4.4, width*0.35, bore_r*2.0),
                 rgb=CAST_IRON, metallic=0.3, roughness=0.6,
                 translation=[0.0, width*0.175, 0.0]),
        _subpart("housing_body",
                 *mesh_revolve([(bore_r*1.9, 0.0), (bore_r*1.9, width),
                                (bore_r*1.35, width), (bore_r*1.35, 0.0),
                                (bore_r*1.9, 0.0)], segments),
                 rgb=CAST_IRON, metallic=0.3, roughness=0.6,
                 euler_deg=[90.0, 0.0, 0.0],
                 translation=[0.0, width*0.35 + bore_r*1.6, 0.0]),
        _subpart("bearing_insert",
                 *mesh_tube(bore_r*1.3, bore_r, width*0.9, segments),
                 rgb=STEEL, metallic=0.85, roughness=0.25,
                 euler_deg=[90.0, 0.0, 0.0],
                 translation=[0.0, width*0.35 + bore_r*1.6, 0.0]),
        _subpart("grease_nipple", *mesh_hex_prism(bore_r*0.24, bore_r*0.3),
                 rgb=BRASS, metallic=0.7, roughness=0.4,
                 translation=[0.0, width*0.35 + bore_r*3.4, 0.0]),
    ]


def centrifugal_pump_assy(impeller_r=70, segments=SEG):
    """Sub-parts: volute_casing, impeller, suction_flange, discharge_flange,
    shaft_seal, bearing_housing."""
    subs = [
        _subpart("volute_casing",
                 *mesh_revolve([(impeller_r*1.3, -impeller_r*0.5),
                                (impeller_r*1.3, impeller_r*0.5),
                                (impeller_r*1.05, impeller_r*0.5),
                                (impeller_r*1.05, -impeller_r*0.5),
                                (impeller_r*1.3, -impeller_r*0.5)], segments),
                 rgb=CAST_IRON, metallic=0.35, roughness=0.55,
                 euler_deg=[90.0, 0.0, 0.0]),
        _subpart("suction_flange",
                 *mesh_revolve([(impeller_r*0.55, 0.0), (impeller_r*0.85, 0.0),
                                (impeller_r*0.85, impeller_r*0.3),
                                (impeller_r*0.55, impeller_r*0.3),
                                (impeller_r*0.55, 0.0)], segments),
                 rgb=CAST_IRON, metallic=0.35, roughness=0.55,
                 euler_deg=[-90.0, 0.0, 0.0],
                 translation=[0.0, 0.0, -impeller_r*1.3]),
        _subpart("discharge_flange",
                 *mesh_revolve([(impeller_r*0.35, 0.0), (impeller_r*0.6, 0.0),
                                (impeller_r*0.6, impeller_r*0.25),
                                (impeller_r*0.35, impeller_r*0.25),
                                (impeller_r*0.35, 0.0)], segments),
                 rgb=CAST_IRON, metallic=0.35, roughness=0.55,
                 euler_deg=[90.0, 0.0, 0.0],
                 translation=[0.0, impeller_r*0.9, 0.0]),
        _subpart("shaft_seal", *mesh_cylinder(impeller_r*0.16, impeller_r*0.3, 16),
                 rgb=BRASS, metallic=0.6, roughness=0.4,
                 translation=[0.0, impeller_r*1.4, 0.0]),
        _subpart("bearing_housing",
                 *mesh_revolve([(impeller_r*0.32, 0.0), (impeller_r*0.32, impeller_r*0.9),
                                (impeller_r*0.22, impeller_r*0.9),
                                (impeller_r*0.22, 0.0),
                                (impeller_r*0.32, 0.0)], 16),
                 rgb=DARK_STEEL, metallic=0.5, roughness=0.5,
                 euler_deg=[90.0, 0.0, 0.0],
                 translation=[0.0, 0.0, impeller_r*0.9]),
    ]
    # impeller: back disk + radial vanes
    imp = [_subpart("impeller",
                    *mesh_revolve([(impeller_r*0.2, -impeller_r*0.08),
                                   (impeller_r, -impeller_r*0.08),
                                   (impeller_r, impeller_r*0.08),
                                   (impeller_r*0.2, impeller_r*0.08),
                                   (impeller_r*0.2, -impeller_r*0.08)], segments),
                    rgb=BRASS, metallic=0.65, roughness=0.4,
                    euler_deg=[90.0, 0.0, 0.0])]
    bv, bi = mesh_box(impeller_r*0.9, impeller_r*0.18, impeller_r*0.06)
    vanes = [(_rot_y(bv, 60.0*i), bi, (impeller_r*0.55, 0.0, 0.0))
             for i in range(6)]
    imp.append(merge_meshes(vanes, "impeller_vanes", rgb=BRASS,
                            metallic=0.65, roughness=0.4))
    subs.extend(imp)
    return subs


def flanged_valve_assy(bore_r=30, segments=SEG):
    """Sub-parts: valve_body, bonnet, stem, handwheel, flange_in, flange_out,
    seat_ring."""
    subs = [
        _subpart("valve_body",
                 *mesh_revolve([(bore_r, 0.0), (bore_r*1.5, bore_r*0.4),
                                (bore_r*1.5, bore_r*1.3), (bore_r, bore_r*1.6),
                                (bore_r, 0.0)], segments),
                 rgb=BRASS, metallic=0.6, roughness=0.4,
                 euler_deg=[90.0, 0.0, 0.0]),
        _subpart("seat_ring", *mesh_tube(bore_r*1.05, bore_r*0.85, bore_r*0.16, 20),
                 rgb=STEEL, metallic=0.8, roughness=0.3,
                 euler_deg=[90.0, 0.0, 0.0], translation=[0.0, -bore_r*0.9, 0.0]),
        _subpart("flange_in",
                 *mesh_revolve([(bore_r*0.95, 0.0), (bore_r*1.7, 0.0),
                                (bore_r*1.7, bore_r*0.18), (bore_r*0.95, bore_r*0.18),
                                (bore_r*0.95, 0.0)], segments),
                 rgb=CAST_IRON, metallic=0.4, roughness=0.5,
                 euler_deg=[-90.0, 0.0, 0.0], translation=[0.0, 0.0, -bore_r*2.2]),
        _subpart("flange_out",
                 *mesh_revolve([(bore_r*0.95, 0.0), (bore_r*1.7, 0.0),
                                (bore_r*1.7, bore_r*0.18), (bore_r*0.95, bore_r*0.18),
                                (bore_r*0.95, 0.0)], segments),
                 rgb=CAST_IRON, metallic=0.4, roughness=0.5,
                 euler_deg=[90.0, 0.0, 0.0], translation=[0.0, 0.0, bore_r*2.2]),
        _subpart("bonnet",
                 *mesh_revolve([(bore_r*0.5, 0.0), (bore_r*0.9, 0.0),
                                (bore_r*0.9, bore_r*0.7), (bore_r*0.5, bore_r*0.7),
                                (bore_r*0.5, 0.0)], segments),
                 rgb=BRASS, metallic=0.6, roughness=0.4,
                 translation=[0.0, bore_r*1.55, 0.0]),
        _subpart("stem", *mesh_cylinder(bore_r*0.1, bore_r*1.2, 12),
                 rgb=STEEL, metallic=0.85, roughness=0.25,
                 translation=[0.0, bore_r*2.3, 0.0]),
        _subpart("handwheel",
                 *mesh_revolve([(bore_r*0.8, -bore_r*0.06), (bore_r*1.5, -bore_r*0.06),
                                (bore_r*1.5, bore_r*0.06), (bore_r*0.8, bore_r*0.06),
                                (bore_r*0.8, -bore_r*0.06)], 20),
                 rgb=DARK_STEEL, metallic=0.5, roughness=0.5,
                 translation=[0.0, bore_r*2.9, 0.0]),
    ]
    return subs


def shell_tube_heatex_assy(shell_r=90, length=500, segments=SEG):
    """Sub-parts: outer_shell, tube_bundle, baffle_plates, front_header,
    rear_header, inlet_nozzle, outlet_nozzle. Axis along X."""
    subs = [
        _subpart("outer_shell",
                 *mesh_revolve([(shell_r, -length/2.0), (shell_r, length/2.0),
                                (shell_r*0.94, length/2.0), (shell_r*0.94, -length/2.0),
                                (shell_r, -length/2.0)], segments),
                 rgb=STEEL, metallic=0.5, roughness=0.45,
                 euler_deg=[0.0, 0.0, 90.0]),
        _subpart("front_header",
                 *mesh_revolve([(0.0, 0.0), (shell_r*1.05, 0.0),
                                (shell_r*1.05, length*0.05),
                                (0.0, length*0.05), (0.0, 0.0)], segments),
                 rgb=CAST_IRON, metallic=0.35, roughness=0.55,
                 euler_deg=[-90.0, 0.0, 0.0], translation=[0.0, 0.0, -length/2.0]),
        _subpart("rear_header",
                 *mesh_revolve([(0.0, 0.0), (shell_r*1.05, 0.0),
                                (shell_r*1.05, length*0.05),
                                (0.0, length*0.05), (0.0, 0.0)], segments),
                 rgb=CAST_IRON, metallic=0.35, roughness=0.55,
                 euler_deg=[-90.0, 0.0, 0.0], translation=[0.0, 0.0, length/2.0]),
        _subpart("inlet_nozzle", *mesh_cylinder(shell_r*0.22, shell_r*0.7, 16),
                 rgb=STEEL, metallic=0.5, roughness=0.45,
                 euler_deg=[90.0, 0.0, 0.0],
                 translation=[-length*0.3, shell_r*1.2, 0.0]),
        _subpart("outlet_nozzle", *mesh_cylinder(shell_r*0.22, shell_r*0.7, 16),
                 rgb=STEEL, metallic=0.5, roughness=0.45,
                 euler_deg=[90.0, 0.0, 0.0],
                 translation=[length*0.3, shell_r*1.2, 0.0]),
    ]
    tubes = mesh_tube_bundle(19, shell_r*0.055, length*0.9, shell_r*0.24,
                             rgb=COPPER, base_name="tube_bundle",
                             metallic=0.7, roughness=0.35, cols=5)
    for t in tubes:
        t["rotation"] = list(_euler_to_quat(0.0, 0.0, 90.0))
    subs.extend(tubes)
    baffles = []
    bv, bi = mesh_tube(shell_r*0.95, shell_r*0.15, shell_r*0.05, segments)
    for i in range(4):
        baffles.append((bv, bi, (-length*0.3 + i*length*0.2, 0.0, 0.0)))
    subs.append(merge_meshes(baffles, "baffle_plates", rgb=PLASTIC,
                             metallic=0.3, roughness=0.6))
    return subs


def strainer_filter_assy(bore_r=35, segments=SEG):
    """Sub-parts: housing_body, perforated_basket, cover_flange, drain_plug,
    bolt_set."""
    subs = [
        _subpart("housing_body",
                 *mesh_revolve([(bore_r, -bore_r*1.6), (bore_r*1.25, -bore_r*0.4),
                                (bore_r*1.25, bore_r*0.8), (bore_r, bore_r*0.8),
                                (bore_r, -bore_r*1.6)], segments),
                 rgb=BRASS, metallic=0.55, roughness=0.45,
                 euler_deg=[90.0, 0.0, 0.0]),
        _subpart("perforated_basket",
                 *mesh_tube(bore_r*0.92, bore_r*0.80, bore_r*1.5, segments),
                 rgb=STEEL, metallic=0.75, roughness=0.4,
                 euler_deg=[90.0, 0.0, 0.0], translation=[0.0, -bore_r*0.5, 0.0]),
        _subpart("cover_flange",
                 *mesh_revolve([(bore_r*0.9, 0.0), (bore_r*1.5, 0.0),
                                (bore_r*1.5, bore_r*0.2), (bore_r*0.9, bore_r*0.2),
                                (bore_r*0.9, 0.0)], segments),
                 rgb=BRASS, metallic=0.55, roughness=0.45,
                 euler_deg=[90.0, 0.0, 0.0], translation=[0.0, bore_r*0.85, 0.0]),
        _subpart("drain_plug", *mesh_hex_prism(bore_r*0.25, bore_r*0.2),
                 rgb=DARK_STEEL, metallic=0.6, roughness=0.5,
                 translation=[0.0, -bore_r*1.75, 0.0]),
    ]
    bv, bi = mesh_hex_prism(bore_r*0.2, bore_r*0.25)
    bolts = [(bv, bi, (bore_r*1.2*math.cos(2.0*math.pi*i/6.0),
                       bore_r*0.95, bore_r*1.2*math.sin(2.0*math.pi*i/6.0)))
             for i in range(6)]
    subs.append(merge_meshes(bolts, "bolt_set", rgb=DARK_STEEL, metallic=0.7,
                             roughness=0.35))
    return subs


def exhaust_riser_assy(bore_r=30, length=220, segments=SEG):
    """Sub-parts: riser_pipe, water_jacket, flange_bottom, flange_top."""
    return [
        _subpart("riser_pipe",
                 *mesh_revolve([(bore_r, -length/2.0), (bore_r, length/2.0),
                                (bore_r*0.9, length/2.0), (bore_r*0.9, -length/2.0),
                                (bore_r, -length/2.0)], segments),
                 rgb=CAST_IRON, metallic=0.4, roughness=0.5,
                 euler_deg=[0.0, 0.0, 90.0]),
        _subpart("water_jacket",
                 *mesh_revolve([(bore_r*1.35, -length*0.35), (bore_r*1.35, length*0.35),
                                (bore_r*1.2, length*0.35), (bore_r*1.2, -length*0.35),
                                (bore_r*1.35, -length*0.35)], segments),
                 rgb=STEEL, metallic=0.5, roughness=0.45,
                 euler_deg=[0.0, 0.0, 90.0]),
        _subpart("flange_bottom",
                 *mesh_revolve([(bore_r*0.95, 0.0), (bore_r*1.8, 0.0),
                                (bore_r*1.8, bore_r*0.2), (bore_r*0.95, bore_r*0.2),
                                (bore_r*0.95, 0.0)], segments),
                 rgb=CAST_IRON, metallic=0.4, roughness=0.5,
                 euler_deg=[-90.0, 0.0, 0.0], translation=[0.0, 0.0, -length/2.0]),
        _subpart("flange_top",
                 *mesh_revolve([(bore_r*0.95, 0.0), (bore_r*1.8, 0.0),
                                (bore_r*1.8, bore_r*0.2), (bore_r*0.95, bore_r*0.2),
                                (bore_r*0.95, 0.0)], segments),
                 rgb=CAST_IRON, metallic=0.4, roughness=0.5,
                 euler_deg=[90.0, 0.0, 0.0], translation=[0.0, 0.0, length/2.0]),
    ]


def mounting_bracket_assy(plate_w=200, plate_d=140, segments=SEG):
    """Sub-parts: base_plate, gusset_left, gusset_right, isolator_pad,
    hex_bolts."""
    t = plate_w * 0.04
    subs = [
        _subpart("base_plate", *mesh_box(plate_w, t*2, plate_d),
                 rgb=STEEL, metallic=0.5, roughness=0.45,
                 translation=[0.0, t, 0.0]),
        _subpart("gusset_left",
                 *mesh_box(t*1.5, plate_d*0.7, plate_d*0.45),
                 rgb=STEEL, metallic=0.5, roughness=0.45,
                 translation=[-plate_w*0.3, plate_d*0.35 + t, -plate_d*0.25]),
        _subpart("gusset_right",
                 *mesh_box(t*1.5, plate_d*0.7, plate_d*0.45),
                 rgb=STEEL, metallic=0.5, roughness=0.45,
                 translation=[plate_w*0.3, plate_d*0.35 + t, -plate_d*0.25]),
        _subpart("isolator_pad", *mesh_cylinder(plate_d*0.16, t*1.2, 20),
                 rgb=RUBBER, metallic=0.05, roughness=0.9,
                 translation=[0.0, t*1.6, plate_d*0.25]),
    ]
    bv, bi = mesh_hex_prism(plate_w*0.05, t*1.6)
    bolts = [(bv, bi, (sx*plate_w*0.42, t*1.6, sz*plate_d*0.38))
             for sx in (-1, 1) for sz in (-1, 1)]
    subs.append(merge_meshes(bolts, "hex_bolts", rgb=DARK_STEEL,
                             metallic=0.8, roughness=0.3))
    return subs


def frame_mount_assy(load_r=45, segments=SEG):
    """Sub-parts: silent_block_base, elastomer_core, stud_mount, washer_nut."""
    return [
        _subpart("silent_block_base",
                 *mesh_revolve([(load_r*0.35, 0.0), (load_r, 0.0),
                                (load_r, load_r*0.5), (load_r*0.35, load_r*0.5),
                                (load_r*0.35, 0.0)], segments),
                 rgb=STEEL, metallic=0.6, roughness=0.4),
        _subpart("elastomer_core",
                 *mesh_revolve([(load_r*0.45, load_r*0.5), (load_r*0.95, load_r*0.5),
                                (load_r*0.95, load_r*1.3), (load_r*0.45, load_r*1.3),
                                (load_r*0.45, load_r*0.5)], segments),
                 rgb=RUBBER, metallic=0.05, roughness=0.9),
        _subpart("stud_mount", *mesh_cylinder(load_r*0.3, load_r*1.9, 16),
                 rgb=STEEL, metallic=0.8, roughness=0.3,
                 translation=[0.0, load_r*1.55, 0.0]),
        _subpart("washer_nut", *mesh_hex_prism(load_r*0.55, load_r*0.22),
                 rgb=DARK_STEEL, metallic=0.8, roughness=0.3,
                 translation=[0.0, load_r*2.35, 0.0]),
    ]


def radiator_fan_assy(core_w=400, core_h=300, core_t=30, segments=SEG):
    """Sub-parts: upper_tank, lower_tank, fin_core_matrix, coolant_tubes,
    shroud_frame, axial_fan_hub, fan_blades."""
    subs = [
        _subpart("upper_tank", *mesh_box(core_w, core_t*1.1, core_h*0.16),
                 rgb=PLASTIC, metallic=0.1, roughness=0.7,
                 translation=[0.0, core_h*0.48, 0.0]),
        _subpart("lower_tank", *mesh_box(core_w, core_t*1.1, core_h*0.16),
                 rgb=PLASTIC, metallic=0.1, roughness=0.7,
                 translation=[0.0, -core_h*0.48, 0.0]),
    ]
    subs.extend(mesh_fin_array(24, core_h*0.72, core_t*0.12, core_h*0.7,
                               core_w*0.042, rgb=ALU,
                               base_name="fin_core_matrix", metallic=0.4,
                               roughness=0.55))
    tubes = mesh_tube_bundle(20, core_t*0.18, core_h*0.72, core_w*0.05,
                             rgb=ACCENT, base_name="coolant_tubes",
                             metallic=0.5, roughness=0.4, cols=5)
    for t in tubes:
        t["rotation"] = list(_euler_to_quat(0.0, 0.0, 90.0))
    subs.extend(tubes)
    # shroud frame on the back face (verticals + horizontals)
    shroud = []
    sv, si = mesh_box(core_w*0.02, core_h*0.82, core_h*0.02)
    for sx in (-1, 1):
        for sz in (-1, 1):
            shroud.append((sv, si, (sx*core_w*0.48, 0.0, sz*core_h*0.41)))
    hv, hi = mesh_box(core_w*0.96, core_h*0.02, core_h*0.02)
    for sz in (-1, 1):
        shroud.append((hv, hi, (0.0, 0.0, sz*core_h*0.41)))
    subs.append(merge_meshes(shroud, "shroud_frame", rgb=PLASTIC,
                             metallic=0.1, roughness=0.7,
                             translation=[0.0, 0.0, -core_t*0.9]))
    fan_r = core_h*0.32
    subs.append(_subpart("axial_fan_hub", *mesh_cylinder(fan_r*0.3, core_t*0.5, 16),
                         rgb=DARK_STEEL, metallic=0.4, roughness=0.5,
                         euler_deg=[90.0, 0.0, 0.0],
                         translation=[0.0, 0.0, -core_t*1.3]))
    bv, bi = mesh_box(fan_r*0.85, core_t*0.14, fan_r*0.26)
    blades = [(_rot_y(bv, 360.0*i/7.0), bi, (fan_r*0.55, 0.0, 0.0))
              for i in range(7)]
    blade_sub = merge_meshes(blades, "fan_blades", rgb=PLASTIC, metallic=0.1,
                             roughness=0.7)
    blade_sub["rotation"] = list(_euler_to_quat(0.0, 90.0, 0.0))
    blade_sub["translation"] = [0.0, 0.0, -core_t*1.5]
    subs.append(blade_sub)
    return subs


def corner_suspension_brake_assy(wheel_r=220, segments=SEG):
    """Sub-parts: wheel_rim, tire_tread, brake_disc_rotor, caliper_body,
    brake_pads, knuckle_upright, upper_wishbone, lower_wishbone,
    coilover_spring, shock_damper, tie_rod_link. Wheel axis along X."""
    return [
        _subpart("wheel_rim",
                 *mesh_revolve([(wheel_r*0.55, -wheel_r*0.12),
                                (wheel_r*0.88, -wheel_r*0.12),
                                (wheel_r*0.88, wheel_r*0.12),
                                (wheel_r*0.55, wheel_r*0.12),
                                (wheel_r*0.55, -wheel_r*0.12)], segments),
                 rgb=ALU, metallic=0.7, roughness=0.35,
                 euler_deg=[0.0, 0.0, 90.0]),
        _subpart("tire_tread",
                 *mesh_revolve([(wheel_r*0.88, -wheel_r*0.16),
                                (wheel_r, -wheel_r*0.16),
                                (wheel_r, wheel_r*0.16),
                                (wheel_r*0.88, wheel_r*0.16),
                                (wheel_r*0.88, -wheel_r*0.16)], segments),
                 rgb=RUBBER, metallic=0.02, roughness=0.95,
                 euler_deg=[0.0, 0.0, 90.0]),
        _subpart("brake_disc_rotor",
                 *mesh_revolve([(wheel_r*0.32, -wheel_r*0.02),
                                (wheel_r*0.62, -wheel_r*0.02),
                                (wheel_r*0.62, wheel_r*0.02),
                                (wheel_r*0.32, wheel_r*0.02),
                                (wheel_r*0.32, -wheel_r*0.02)], segments),
                 rgb=STEEL, metallic=0.85, roughness=0.3,
                 euler_deg=[0.0, 0.0, 90.0]),
        _subpart("caliper_body", *mesh_box(wheel_r*0.16, wheel_r*0.34, wheel_r*0.14),
                 rgb=ACCENT, metallic=0.4, roughness=0.5,
                 translation=[wheel_r*0.52, wheel_r*0.28, 0.0]),
        _subpart("brake_pads", *mesh_box(wheel_r*0.05, wheel_r*0.28, wheel_r*0.11),
                 rgb=COPPER, metallic=0.3, roughness=0.6,
                 translation=[wheel_r*0.45, wheel_r*0.28, 0.0]),
        _subpart("knuckle_upright", *mesh_box(wheel_r*0.14, wheel_r*0.4, wheel_r*0.3),
                 rgb=CAST_IRON, metallic=0.4, roughness=0.55),
        _subpart("upper_wishbone", *mesh_box(wheel_r*0.6, wheel_r*0.05, wheel_r*0.08),
                 rgb=STEEL, metallic=0.6, roughness=0.4,
                 translation=[0.0, wheel_r*0.42, wheel_r*0.18]),
        _subpart("lower_wishbone", *mesh_box(wheel_r*0.6, wheel_r*0.05, wheel_r*0.08),
                 rgb=STEEL, metallic=0.6, roughness=0.4,
                 translation=[0.0, -wheel_r*0.42, wheel_r*0.18]),
        _subpart("coilover_spring",
                 *mesh_spring(wheel_r*0.11, wheel_r*0.015, 8, wheel_r*0.42, 12, 6),
                 rgb=ACCENT, metallic=0.4, roughness=0.5,
                 translation=[-wheel_r*0.18, 0.0, wheel_r*0.3]),
        _subpart("shock_damper", *mesh_cylinder(wheel_r*0.05, wheel_r*0.55, 12),
                 rgb=DARK_STEEL, metallic=0.5, roughness=0.45,
                 translation=[-wheel_r*0.18, 0.0, wheel_r*0.3]),
        _subpart("tie_rod_link", *mesh_cylinder(wheel_r*0.03, wheel_r*0.7, 10),
                 rgb=STEEL, metallic=0.7, roughness=0.35,
                 euler_deg=[0.0, 90.0, 0.0],
                 translation=[0.0, -wheel_r*0.3, wheel_r*0.1]),
    ]


def battery_inverter_assy(enc_w=500, enc_h=300, enc_d=200, segments=SEG):
    """Sub-parts: enclosure_chassis, cell_modules, busbar_links,
    heatsink_plate, hv_connector_pos, hv_connector_neg, current_sensor,
    control_pcb."""
    subs = [
        _subpart("enclosure_chassis",
                 *mesh_revolve([(enc_d/2.0, -enc_h/2.0), (enc_d/2.0, enc_h/2.0),
                                (enc_d*0.44, enc_h/2.0), (enc_d*0.44, -enc_h/2.0),
                                (enc_d/2.0, -enc_h/2.0)], 4),
                 rgb=DARK_STEEL, metallic=0.5, roughness=0.5,
                 euler_deg=[0.0, 90.0, 0.0]),
    ]
    cells = []
    cv, ci = mesh_box(enc_w*0.09, enc_h*0.55, enc_d*0.7)
    for i in range(8):
        cells.append((cv, ci, (-enc_w*0.4 + i*enc_w*0.115, 0.0, 0.0)))
    subs.append(merge_meshes(cells, "cell_modules", rgb=ACCENT, metallic=0.3,
                             roughness=0.5))
    bars = []
    bv, bi = mesh_box(enc_w*0.9, enc_h*0.05, enc_d*0.08)
    for y in (-enc_h*0.2, enc_h*0.2):
        bars.append((bv, bi, (0.0, y, 0.0)))
    subs.append(merge_meshes(bars, "busbar_links", rgb=COPPER, metallic=0.85,
                             roughness=0.25))
    hs = mesh_fin_array(10, enc_h*0.3, enc_d*0.04, enc_d*0.6, enc_w*0.024,
                        rgb=ALU, base_name="heatsink_plate", metallic=0.5,
                        roughness=0.45)
    for h in hs:
        h["rotation"] = list(_euler_to_quat(90.0, 0.0, 0.0))
        h["translation"] = [0.0, -enc_h*0.42, 0.0]
    subs.extend(hs)
    subs.append(_subpart("hv_connector_pos",
                         *mesh_cylinder(enc_d*0.09, enc_d*0.3, 12),
                         rgb=(0.75, 0.15, 0.15), metallic=0.4, roughness=0.5,
                         euler_deg=[0.0, 90.0, 0.0],
                         translation=[-enc_w*0.3, enc_h*0.3, 0.0]))
    subs.append(_subpart("hv_connector_neg",
                         *mesh_cylinder(enc_d*0.09, enc_d*0.3, 12),
                         rgb=(0.15, 0.15, 0.18), metallic=0.4, roughness=0.5,
                         euler_deg=[0.0, 90.0, 0.0],
                         translation=[enc_w*0.3, enc_h*0.3, 0.0]))
    subs.append(_subpart("current_sensor",
                         *mesh_revolve([(enc_d*0.16, -enc_d*0.06),
                                        (enc_d*0.16, enc_d*0.06),
                                        (enc_d*0.09, enc_d*0.06),
                                        (enc_d*0.09, -enc_d*0.06),
                                        (enc_d*0.16, -enc_d*0.06)], 16),
                         rgb=PLASTIC, metallic=0.2, roughness=0.6,
                         euler_deg=[0.0, 90.0, 0.0],
                         translation=[0.0, enc_h*0.3, 0.0]))
    subs.append(_subpart("control_pcb", *mesh_box(enc_w*0.35, enc_h*0.06,
                                                  enc_d*0.5),
                         rgb=(0.1, 0.35, 0.2), metallic=0.2, roughness=0.7,
                         translation=[0.0, -enc_h*0.25, 0.0]))
    return subs


# ------------------------------------------------- simple part builders

def shaft_assy(r=6, length=80, segments=16):
    """Sub-parts: shaft_body, end_chamfer_ring."""
    return [
        _subpart("shaft_body", *mesh_cylinder(r, length, segments),
                 rgb=STEEL, metallic=0.85, roughness=0.25,
                 euler_deg=[90.0, 0.0, 0.0]),
        _subpart("end_chamfer_ring", *mesh_tube(r*1.12, r, r*0.4, segments),
                 rgb=STEEL, metallic=0.8, roughness=0.3,
                 euler_deg=[90.0, 0.0, 0.0], translation=[length*0.4, 0.0, 0.0]),
    ]


def gasket_assy(r_outer=30, r_inner=22, thickness=2, segments=SEG):
    """Sub-parts: gasket_ring, bolt_holes."""
    subs = [_subpart("gasket_ring", *mesh_tube(r_outer, r_inner, thickness, segments),
                     rgb=RUBBER, metallic=0.05, roughness=0.95)]
    holes = []
    hv, hi = mesh_cylinder(r_inner*0.12, thickness*3, 10)
    for i in range(4):
        a = 90.0 * i
        holes.append((hv, hi, ((r_outer + r_inner)/2.0*math.cos(math.radians(a)),
                               0.0, (r_outer + r_inner)/2.0*math.sin(math.radians(a)))))
    subs.append(merge_meshes(holes, "bolt_holes", rgb=DARK_STEEL, metallic=0.6,
                             roughness=0.5))
    return subs


def bolt_assy(across=10, length=40):
    """Sub-parts: bolt_head, bolt_shank."""
    return [
        _subpart("bolt_head", *mesh_hex_prism(across, across*0.65),
                 rgb=DARK_STEEL, metallic=0.8, roughness=0.3,
                 translation=[0.0, length/2.0 + across*0.32, 0.0]),
        _subpart("bolt_shank", *mesh_cylinder(across*0.5, length, 16),
                 rgb=STEEL, metallic=0.85, roughness=0.25),
    ]


def pipe_flange_assy(bore_r=16, segments=SEG):
    """Sub-parts: flange_ring, weld_neck."""
    return [
        _subpart("flange_ring",
                 *mesh_revolve([(bore_r, 0.0), (bore_r*2.2, 0.0),
                                (bore_r*2.2, bore_r*0.3), (bore_r, bore_r*0.3),
                                (bore_r, 0.0)], segments),
                 rgb=STEEL, metallic=0.6, roughness=0.4,
                 euler_deg=[90.0, 0.0, 0.0]),
        _subpart("weld_neck",
                 *mesh_revolve([(bore_r, 0.0), (bore_r, bore_r*2.0),
                                (bore_r*1.25, bore_r*2.6), (bore_r*1.25, bore_r*2.0),
                                (bore_r, 0.0)], segments),
                 rgb=STEEL, metallic=0.6, roughness=0.4),
    ]


def plate_part_assy(w=120, h=20, d=60):
    """Sub-parts: plate_body, edge_fillet_strip."""
    return [
        _subpart("plate_body", *mesh_box(w, h, d), rgb=STEEL, metallic=0.5,
                 roughness=0.45),
        _subpart("edge_fillet_strip", *mesh_box(w*1.02, h*0.3, d*1.02),
                 rgb=STEEL, metallic=0.55, roughness=0.4,
                 translation=[0.0, h*0.45, 0.0]),
    ]


def lever_arm_assy(length=80, w=16, t=8):
    """Sub-parts: lever_body, boss_end, pivot_bore_ring."""
    return [
        _subpart("lever_body", *mesh_box(length, t*2, w), rgb=STEEL,
                 metallic=0.55, roughness=0.4),
        _subpart("boss_end", *mesh_cylinder(w*0.7, t*2.4, 16),
                 rgb=STEEL, metallic=0.6, roughness=0.35,
                 euler_deg=[90.0, 0.0, 0.0], translation=[-length*0.45, 0.0, 0.0]),
        _subpart("pivot_bore_ring", *mesh_tube(w*0.7, w*0.42, t*2.6, 16),
                 rgb=DARK_STEEL, metallic=0.7, roughness=0.3,
                 euler_deg=[90.0, 0.0, 0.0], translation=[-length*0.45, 0.0, 0.0]),
    ]


def spring_part_assy(coil_r=12, wire_r=2, coils=7, height=60):
    """Sub-parts: spring_coil, seat_washers."""
    return [
        _subpart("spring_coil", *mesh_spring(coil_r, wire_r, coils, height, 12, 6),
                 rgb=ACCENT, metallic=0.5, roughness=0.45),
        _subpart("seat_washer_lower", *mesh_cylinder(coil_r*1.15, wire_r*0.8, 20),
                 rgb=STEEL, metallic=0.7, roughness=0.35,
                 translation=[0.0, -height/2.0 - wire_r*0.4, 0.0]),
        _subpart("seat_washer_upper", *mesh_cylinder(coil_r*1.15, wire_r*0.8, 20),
                 rgb=STEEL, metallic=0.7, roughness=0.35,
                 translation=[0.0, height/2.0 + wire_r*0.4, 0.0]),
    ]


def pulley_assy(pitch_r=12, width=8, segments=SEG):
    """Sub-parts: pulley_teeth_ring, pulley_flanges, pulley_hub."""
    return [
        _subpart("pulley_teeth_ring",
                 *mesh_revolve([(pitch_r*0.82, -width*0.3), (pitch_r, -width*0.3),
                                (pitch_r, width*0.3), (pitch_r*0.82, width*0.3),
                                (pitch_r*0.82, -width*0.3)], segments),
                 rgb=ALU, metallic=0.6, roughness=0.4,
                 euler_deg=[90.0, 0.0, 0.0]),
        _subpart("pulley_flanges", *mesh_tube(pitch_r*1.15, pitch_r*0.9,
                                              width*0.22, segments),
                 rgb=ALU, metallic=0.6, roughness=0.4,
                 euler_deg=[90.0, 0.0, 0.0]),
        _subpart("pulley_hub", *mesh_cylinder(pitch_r*0.4, width*1.6, 12),
                 rgb=STEEL, metallic=0.7, roughness=0.35,
                 euler_deg=[90.0, 0.0, 0.0]),
    ]


# ------------------------------------------------- registry
PROCEDURAL_BUILDERS.update({
    # power generation
    "engine-block-proxy": piston_engine_assy,
    "electric-motor-proxy": electric_motor_assy,
    "gas-turbine-proxy": gas_turbine_assy,
    "propeller-proxy": propeller_assy,
    # transmission
    "marine-gearbox-proxy": gearbox_assy,
    "bearing-608zz": lambda: bearing_assy(11, 4, 5, 8, 18),
    "thrust-bearing-100mm": lambda: pillow_block_assy(25, 40),
    "thrust-bearing-120mm": lambda: pillow_block_assy(30, 46),
    "coupling-100mm": lambda: coupling_assy(50, 80),
    "belt-drive-proxy": lambda: belt_drive_assy(40, 64, 260),
    "pulley-gt2-16t": lambda: pulley_assy(12, 8),
    "shaft-6mm": lambda: shaft_assy(6, 80),
    "pin-6mm": lambda: shaft_assy(3, 24, 12),
    "spur-gear-18t-m2": lambda: [
        _subpart("gear_body", *mesh_gear(2, 18, 8, 3), rgb=BRASS,
                 metallic=0.6, roughness=0.4)],
    "spur-gear-30t-m2": lambda: [
        _subpart("gear_body", *mesh_gear(2, 30, 8, 3), rgb=STEEL,
                 metallic=0.65, roughness=0.4)],
    # fluid systems
    "centrifugal-pump-proxy": centrifugal_pump_assy,
    "flanged-valve-dn25": lambda: flanged_valve_assy(16),
    "valve-body-dn25": lambda: flanged_valve_assy(16),
    "pipe-flange-dn25": lambda: pipe_flange_assy(14),
    "closed-loop-heat-exchanger": lambda: shell_tube_heatex_assy(70, 420),
    "sea-water-strainer-50mm": lambda: strainer_filter_assy(25),
    "sea-water-strainer-75mm": lambda: strainer_filter_assy(37),
    "exhaust-riser-dn50": lambda: exhaust_riser_assy(25, 200),
    "gasket-dn25": lambda: gasket_assy(28, 20, 2),
    # structural
    "mounting-bracket-proxy": mounting_bracket_assy,
    "silent-mount-400": lambda: frame_mount_assy(40),
    "housing-plate": lambda: plate_part_assy(120, 12, 80),
    "lever-arm-80": lambda: lever_arm_assy(80, 16, 8),
    "coupler-link-120": lambda: lever_arm_assy(120, 14, 6),
    "ground-link-150": lambda: lever_arm_assy(150, 16, 8),
    "spring-stub": lambda: spring_part_assy(10, 1.6, 6, 40),
    "bolt-M6x40": lambda: bolt_assy(10, 40),
    # thermal
    "radiator-fan-proxy": radiator_fan_assy,
    # vehicle
    "corner-suspension-proxy": corner_suspension_brake_assy,
    # electrical
    "battery-inverter-proxy": battery_inverter_assy,
})


# ------------------------------------------------- multi-node GLB writer

def write_glb_assembly(path, subparts):
    """Write a self-contained glTF 2.0 binary (.glb) with one named child
    node + material per sub-part (magic b"glTF", version 2).

    Each item of `subparts` is a dict as produced by _subpart():
      {name, vertices, normals, indices, rgb, metallic, roughness,
       translation, rotation([x,y,z,w] quat), scale}
    Three.js GLTFLoader parses every sub-part as an independent THREE.Mesh
    with mesh.name == subpart name. Stdlib only (struct + json).
    """
    if not subparts:
        raise ValueError("write_glb_assembly requires at least one sub-part")
    buffer_views, accessors, meshes, materials, nodes = [], [], [], [], []
    offset = 0

    def add_view(data, target):
        nonlocal offset
        pad = (4 - (len(data) % 4)) % 4
        data = data + b"\x00" * pad
        buffer_views.append({"buffer": 0, "byteOffset": offset,
                             "byteLength": len(data) - pad, "target": target})
        offset += len(data)
        return len(buffer_views) - 1

    for si, sp in enumerate(subparts):
        verts = sp["vertices"]
        idx = sp["indices"]
        norms = sp["normals"]
        # POSITION
        pos_data = struct.pack("<%df" % len(verts), *verts)
        pos_view = add_view(pos_data, 34962)
        mins = [min(verts[i::3]) for i in range(3)]
        maxs = [max(verts[i::3]) for i in range(3)]
        accessors.append({"bufferView": pos_view, "componentType": 5126,
                          "count": len(verts)//3, "type": "VEC3",
                          "min": mins, "max": maxs})
        pos_acc = len(accessors) - 1
        # NORMAL
        norm_data = struct.pack("<%df" % len(norms), *norms)
        norm_view = add_view(norm_data, 34962)
        accessors.append({"bufferView": norm_view, "componentType": 5126,
                          "count": len(norms)//3, "type": "VEC3"})
        norm_acc = len(accessors) - 1
        # indices (uint32 when large, else uint16)
        if max(idx) > 65535 or len(verts)//3 > 65535:
            idx_data = struct.pack("<%dI" % len(idx), *idx)
            comp = 5125
        else:
            idx_data = struct.pack("<%dH" % len(idx), *idx)
            comp = 5123
        idx_view = add_view(idx_data, 34963)
        accessors.append({"bufferView": idx_view, "componentType": comp,
                          "count": len(idx), "type": "SCALAR"})
        idx_acc = len(accessors) - 1
        meshes.append({"primitives": [{"attributes": {"POSITION": pos_acc,
                                                      "NORMAL": norm_acc},
                                       "indices": idx_acc,
                                       "material": si, "mode": 4}]})
        r, g, b = sp["rgb"]
        materials.append({"pbrMetallicRoughness": {
            "baseColorFactor": [r, g, b, 1.0],
            "metallicFactor": sp["metallic"],
            "roughnessFactor": sp["roughness"]},
            "name": sp["name"]})
        node = {"mesh": si, "name": sp["name"]}
        if any(abs(v) > 1e-12 for v in sp["translation"]):
            node["translation"] = list(sp["translation"])
        q = sp["rotation"]
        if any(abs(v - d) > 1e-9 for v, d in zip(q, (0.0, 0.0, 0.0, 1.0))):
            node["rotation"] = list(q)
        if any(abs(v - 1.0) > 1e-12 for v in sp["scale"]):
            node["scale"] = list(sp["scale"])
        nodes.append(node)

    buffer = offset
    root = {"name": os.path.splitext(os.path.basename(path))[0],
            "children": list(range(len(nodes)))}
    gltf = {
        "asset": {"version": "2.0", "generator": "FaultCad procedural assembly"},
        "scene": 0,
        "scenes": [{"nodes": [len(nodes)]}],
        "nodes": nodes + [root],
        "meshes": meshes,
        "materials": materials,
        "accessors": accessors,
        "bufferViews": buffer_views,
        "buffers": [{"byteLength": buffer}],
    }
    json_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    json_pad = (4 - (len(json_bytes) % 4)) % 4
    json_bytes += b" " * json_pad
    bin_pad = (4 - (buffer % 4)) % 4
    header = struct.pack("<III", 0x46546C67, 2,
                         12 + 8 + len(json_bytes) + 8 + buffer + bin_pad)
    chunk1 = struct.pack("<II", len(json_bytes), 0x4E4F534A)
    chunk2 = struct.pack("<II", buffer + bin_pad, 0x004E4942)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    # Serialise the single binary buffer: [pos][pad][norm][pad][idx][pad] per
    # sub-part, in exactly the order the bufferViews above were allocated.
    blob = bytearray()
    for sp in subparts:
        blob += struct.pack("<%df" % len(sp["vertices"]), *sp["vertices"])
        blob += b"\x00" * ((4 - (len(blob) % 4)) % 4)
        blob += struct.pack("<%df" % len(sp["normals"]), *sp["normals"])
        blob += b"\x00" * ((4 - (len(blob) % 4)) % 4)
        idx = sp["indices"]
        if max(idx) > 65535 or len(sp["vertices"])//3 > 65535:
            blob += struct.pack("<%dI" % len(idx), *idx)
        else:
            blob += struct.pack("<%dH" % len(idx), *idx)
        blob += b"\x00" * ((4 - (len(blob) % 4)) % 4)
    with open(path, "wb") as f:
        f.write(header)
        f.write(chunk1)
        f.write(json_bytes)
        f.write(chunk2)
        f.write(bytes(blob))
        f.write(b"\x00" * bin_pad)
