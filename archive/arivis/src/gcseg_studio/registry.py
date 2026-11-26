"""Registry of known per-data YAML files, so a run that cannot see its document path (arivis Python Segmenter) can
still auto-load the right parameters: entries are matched by data fingerprint (shape z,c,y,x [+ dtype, voxel size]).

Stored in %APPDATA%/gcseg/known_data.yaml (or ~/.gcseg/known_data.yaml); written by GC Studio and arivis-sync.
"""
import os

import yaml


def _registry_path():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.environ.get("GCSEG_REGISTRY") or os.path.join(base, "gcseg", "known_data.yaml")


def _load():
    p = _registry_path()
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as f:
        return yaml.safe_load(f) or []


def remember(config_path, shape, dtype="", voxel_um=None, data_path=None):
    entries = [e for e in _load() if os.path.normcase(e["config"]) != os.path.normcase(os.path.abspath(config_path))]
    entries.append({"config": os.path.abspath(config_path), "data": os.path.abspath(data_path) if data_path else None,
                    "shape": [int(v) for v in shape], "dtype": str(dtype),
                    "voxel_um": [round(float(v), 4) for v in voxel_um] if voxel_um else None})
    p = _registry_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        yaml.safe_dump(entries, f, sort_keys=False)
    os.replace(tmp, p)


def find(shape, dtype=None, voxel_um=None, scale_ok=True):
    """Config path whose data fingerprint matches. `shape` may be a scaled view (arivis Input ROI scaling): with
    scale_ok, a match on z/y/x ratio within one voxel is accepted. Returns None unless exactly one candidate matches."""
    z, c, y, x = [int(v) for v in shape]
    hits = []
    for e in _load():
        ez, ec, ey, ex = e["shape"]
        if ec != c or not os.path.exists(e["config"]):
            continue
        if (ez, ey, ex) == (z, y, x):
            hits.append(e)
        elif scale_ok and ex and ey:
            s = x / float(ex)
            if abs(ey * s - y) <= 1 and abs(ex * s - x) <= 1 and (abs(ez * s - z) <= 1 or ez == z):
                hits.append(e)
    exact = [e for e in hits if dtype is None or not e["dtype"] or e["dtype"] == str(dtype)]
    return exact[0]["config"] if len(exact) == 1 else None
