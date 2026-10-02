"""Per-data parameter file: a YAML sibling of the data, the single source of a sample's method parameters.

    data/M434F/M434F.sis   ->  data/M434F/M434F.gcseg.yaml
    data/M434F.tif         ->  data/M434F.gcseg.yaml
    data/M434F.ome.zarr    ->  data/M434F.gcseg.yaml

Content (human-editable; written by GC Studio, read by every front-end):

    method: gc_subtraction
    params:            # method parameters by internal name (see `pixi run gcseg list`)
      seed: 5.0
      ...
    framework:         # analysis grid / runtime (bin_xy, bin_z, slab_z, use_gpu, workers, voxel_*_um)
      voxel_xy_um: 9.5887
    channels: {gc: 2, ref: 1}   # 1-based
    calibration_um: [2.0, 4.794, 4.794]   # TRUE full-resolution voxel (z, y, x); overrides a wrong/missing file calibration
    data_shape: [1804, 2, 2560, 2160]     # full-resolution (z, c, y, x); lets scaled views derive their voxel size
    history:           # appended automatically, newest last (kept to the last 50)
      - {time: ..., event: run|save, source: studio|arivis|cli, n_objects: ...}

Missing keys fall back to the method defaults; unknown keys raise (typos must not be silently ignored).
Writes are atomic (temp file + replace), so a crash never leaves a half-written file.
"""
import datetime
import os

import yaml

from gcseg import FRAMEWORK_PARAMS, get_method

SUFFIX = ".gcseg.yaml"
MAX_HISTORY = 50


def sibling_path(data_path):
    p = os.path.abspath(data_path).rstrip("\\/")
    for ext in (".ome.zarr", ".zarr", ".ome.tif", ".ome.tiff", ".tif", ".tiff", ".sis"):
        if p.lower().endswith(ext):
            return p[:-len(ext)] + SUFFIX
    return os.path.splitext(p)[0] + SUFFIX


class SampleConfig(object):
    """Resolved parameters for one sample = method defaults <- YAML file <- explicit overrides."""

    def __init__(self, path, method="gc_subtraction"):
        self.path = os.path.abspath(path)
        self.data = {"method": method, "params": {}, "framework": {}, "channels": {}, "history": [],
                     "calibration_um": None, "data_shape": None}
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as f:
                loaded = yaml.safe_load(f) or {}
            for k in ("params", "framework", "channels"):
                loaded.setdefault(k, {})
            loaded.setdefault("history", [])
            self.data.update(loaded)
        self.method = get_method(self.data["method"])
        self.validate()

    @classmethod
    def for_data(cls, data_path, method="gc_subtraction"):
        return cls(sibling_path(data_path), method)

    # ------------------------------------------------------------------ values
    def validate(self):
        self.params = self.method.validate(self.data["params"])                 # raises on unknown / out of range
        fw = {p.name: p.default for p in FRAMEWORK_PARAMS}
        unknown = sorted(set(self.data["framework"]) - set(fw))
        if unknown:
            raise KeyError("unknown framework key(s) in %s: %s" % (self.path, unknown))
        for p in FRAMEWORK_PARAMS:
            if p.name in self.data["framework"]:
                fw[p.name] = p.coerce(self.data["framework"][p.name])
        self.framework = fw
        ch = {r.name: r.default_channel for r in self.method.roles}
        ch.update({k: int(v) for k, v in self.data["channels"].items()})
        self.channels = ch
        return self

    def set(self, params=None, framework=None, channels=None):
        """Update values (internal names); stores only differences from the defaults, so the file stays short."""
        defaults = self.method.defaults()
        for k, v in (params or {}).items():
            self.data["params"][k] = v
        for k, v in (framework or {}).items():
            self.data["framework"][k] = v
        for k, v in (channels or {}).items():
            self.data["channels"][k] = int(v)
        self.validate()
        self.data["params"] = {k: v for k, v in self.params.items() if v != defaults[k]}
        fwd = {p.name: p.default for p in FRAMEWORK_PARAMS}
        self.data["framework"] = {k: v for k, v in self.framework.items() if v != fwd[k]}
        return self

    def voxel_for(self, shape_zyx, reported_voxel_um=None):
        """Voxel size (z, y, x) um for data of `shape_zyx`: the stored full-resolution calibration scaled by
        data_shape / shape (works for any scaled view, e.g. arivis Input ROI at 50 %). Falls back to `reported`."""
        cal, full = self.data.get("calibration_um"), self.data.get("data_shape")
        if not cal:
            return tuple(reported_voxel_um) if reported_voxel_um else None
        if not full:
            return tuple(float(c) for c in cal)
        fz, fy, fx = full[0], full[-2], full[-1]
        z, y, x = shape_zyx
        return (cal[0] * fz / float(z), cal[1] * fy / float(y), cal[2] * fx / float(x))

    def set_data(self, shape_zcyx=None, calibration_um=None):
        if shape_zcyx is not None:
            self.data["data_shape"] = [int(v) for v in shape_zcyx]
        if calibration_um is not None:
            self.data["calibration_um"] = [float(v) for v in calibration_um]
        return self

    # ------------------------------------------------------------------ persistence
    def save(self, event="save", source="studio", **info):
        entry = {"time": datetime.datetime.now().isoformat(timespec="seconds"), "event": event, "source": source}
        entry.update({k: v for k, v in info.items() if v is not None})
        self.data["history"] = (list(self.data.get("history") or []) + [entry])[-MAX_HISTORY:]
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        header = ("# gcseg per-data parameters (GC Studio). Edit freely; unknown keys are rejected.\n"
                  "# Missing values use the method defaults (`pixi run gcseg list`).\n")
        body = {"method": self.data["method"], "channels": self.channels,
                "calibration_um": self.data.get("calibration_um"), "data_shape": self.data.get("data_shape"),
                "params": self.data["params"], "framework": self.data["framework"], "history": self.data["history"]}
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(header)
            yaml.safe_dump(body, f, sort_keys=False, default_flow_style=False)
        os.replace(tmp, self.path)
        return self.path
