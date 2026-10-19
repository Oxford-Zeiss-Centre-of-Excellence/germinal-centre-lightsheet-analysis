"""Run folders: the one output format every front end writes and every QA renderer reads.

    runs/<sample>/      one folder per sample (data id); a re-run replaces it. Runs whose sample is unknown
                        (arivis without a config) fall back to runs/<YYYYmmdd-HHMMSS>_<method>/.
        labels.tif     analysis-grid labels (z, y, x), uint16 (uint32 above 65534 objects), zlib
        run.json       method, n_objects, voxel_um_zyx, bin_factors_zyx, input_voxel_um_zyx, input_bounds,
                       channels_0based, method_params, framework, time, front_end [, source, source_level, sample]

`input_bounds` are inclusive voxel indices of the analysed input grid (arivis Input ROI / OME-Zarr level grid),
`input_voxel_um_zyx` its voxel size. With these, a renderer maps the labels back onto any copy of the raw data
(full-resolution TIFF or another pyramid level). `source` (headless runs) is the analysed file; arivis cannot see
its document path, so arivis runs need `--raw`.
"""
import glob
import json
import os
import time

import numpy as np

# <repo>/runs (gitignored) unless GCSEG_RUN_DIR is set; read at call time so tests can redirect it.
DEFAULT_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "runs"))


def run_root(root=None):
    return root or os.environ.get("GCSEG_RUN_DIR") or DEFAULT_ROOT


def save_run(labels, meta, root=None, name=None):
    """Write labels.tif + run.json into the run folder `name` (default: meta["sample"], else a timestamped
    <time>_<method>); returns its path. An existing run folder of that name is replaced as a whole (no stale
    renderings); a non-run directory of that name is refused. meta must hold at least method."""
    import shutil
    import tifffile
    stamp = time.strftime("%Y%m%d-%H%M%S")
    run = os.path.join(run_root(root), name or meta.get("sample") or "%s_%s" % (stamp, meta["method"]))
    if os.path.isdir(run):
        if not os.path.isfile(os.path.join(run, "run.json")):
            raise FileExistsError("%s exists and is not a run folder (no run.json); not replacing it" % run)
        shutil.rmtree(run)
    os.makedirs(run)
    lab = labels.astype(np.uint16 if labels.max() < 65535 else np.uint32)
    tifffile.imwrite(os.path.join(run, "labels.tif"), lab, compression="zlib",
                     imagej=lab.dtype == np.uint16, metadata={"axes": "ZYX"} if lab.dtype == np.uint16 else None)
    meta = dict(meta, n_objects=int(labels.max()), labels_shape_zyx=list(lab.shape))
    meta.setdefault("time", time.strftime("%Y-%m-%d %H:%M:%S"))
    with open(os.path.join(run, "run.json"), "w") as f:
        json.dump(meta, f, indent=1, default=str)
    return run


def grid_meta(shape_zyx, voxel_um, factors, origin_zyx=(0, 0, 0)):
    """run.json geometry keys for labels binned by `factors` from an input grid of `shape_zyx` at `voxel_um`."""
    (z0, y0, x0), (nz, ny, nx) = origin_zyx, shape_zyx
    return {"voxel_um_zyx": [float(v) * f for v, f in zip(voxel_um, factors)], "bin_factors_zyx": list(factors),
            "input_voxel_um_zyx": [float(v) for v in voxel_um],
            "input_bounds": {"z": [z0, z0 + nz - 1], "y": [y0, y0 + ny - 1], "x": [x0, x0 + nx - 1]}}


def latest_run(root=None):
    root = run_root(root)
    runs = [d for d in glob.glob(os.path.join(root, "*")) if os.path.isfile(os.path.join(d, "run.json"))]
    if not runs:
        raise SystemExit("no runs found in %s" % root)
    return max(runs, key=lambda d: os.path.getmtime(os.path.join(d, "run.json")))   # newest written


def load_run(run_dir):
    import tifffile
    with open(os.path.join(run_dir, "run.json")) as f:
        meta = json.load(f)
    return tifffile.imread(os.path.join(run_dir, "labels.tif")), meta
