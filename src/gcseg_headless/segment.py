"""Segment one sample from its OME-Zarr (or TIFF) with the parameters of its per-sample YAML.

The analysis grid defaults to OME-Zarr level 1 (2x binned in z, y, x): the grid the validated arivis runs used
(Input ROI scaling 50 %). A TIFF has only full resolution, so it is binned 2x by default instead.
"""
import os
import time

from gcseg import runner, runs
from gcseg.io import open_stack
from gcseg.io.sources import is_zarr
from gcseg_studio.config import SampleConfig

ZARR_LEVEL = 1
TIFF_BIN = 2


def sample_name(path):
    return os.path.basename(path.rstrip("/\\")).split(".")[0]


def segment(data, level=None, bin_factor=None, root=None, log=print, extra_meta=None, params_override=None):
    """Run the sample's method on `data`; returns the run folder. Appends a `run` entry to the sample's YAML.
    `extra_meta` (e.g. project, group) is stored in run.json and carried into results.json / summary.csv.
    `params_override` (parameter sweeps) is applied on top of the YAML for this run only: the YAML is not saved."""
    zarr = is_zarr(data)
    level = (ZARR_LEVEL if zarr else 0) if level is None else level
    src = open_stack(data, level)
    cfg = SampleConfig.for_data(data)
    if params_override:
        cfg.set(params=params_override)                              # validated; in memory only
    if not os.path.exists(cfg.path):
        log("WARNING no %s -> method defaults (create it with `pixi run gc-studio %s`)" % (cfg.path, data))
    method = cfg.method.name
    channels = {k: v - 1 for k, v in cfg.channels.items()}
    fw = dict(cfg.framework)
    if bin_factor is not None:                                     # explicit --bin wins over the YAML
        fw["bin_xy"] = fw["bin_z"] = bin_factor
    elif not zarr and fw.get("bin_xy", 1) == 1 and fw.get("bin_z", 1) == 1:
        fw["bin_xy"] = fw["bin_z"] = TIFF_BIN
    vox = cfg.voxel_for(src.shape, src.voxel_um) or src.voxel_um
    if not (fw.get("voxel_xy_um") or fw.get("voxel_z_um")):
        fw["voxel_z_um"], fw["voxel_xy_um"] = float(vox[0]), float(vox[1])
    name = sample_name(data)
    log("%s: %s level %d shape %s voxel %s um | %s | channels %s | params %s"
        % (name, data, level, src.shape, tuple(round(v, 3) for v in vox), method, cfg.channels, cfg.params or "defaults"))

    last = [-10.0]

    def progress(p):                                                # reading 0-25 %; the method logs its own steps
        if p <= 25 and (p - last[0] >= 10 or p == 25):
            last[0] = p
            log("  %3.0f%%  (%.0fs)" % (p, time.time() - t0))

    t0 = time.time()
    def steps(msg):                                                 # the method's own steps; skip per-slab reads
        if not msg.startswith("read "):
            log("  %s  (%.0fs)" % (msg, time.time() - t0))

    labels, factors = runner.segment_binned(method, src.shape, src.voxel_um, src.read_slab, channels, cfg.params, fw,
                                            progress=progress, log=steps, parallel_reads=True)   # files: thread-safe
    n = int(labels.max())
    fwv = runner.validate_framework(fw)
    used = (fwv["voxel_z_um"], fwv["voxel_xy_um"], fwv["voxel_xy_um"])
    meta = {"method": method, "front_end": "headless", "sample": name, "source": os.path.abspath(data),
            "source_level": level, "channels_0based": channels, "method_params": cfg.params, "framework": fwv,
            "config": cfg.path, "seconds": round(time.time() - t0, 1)}
    meta.update(runs.grid_meta(src.shape, used, factors))
    meta.update({k: v for k, v in (extra_meta or {}).items() if v is not None})
    run = runs.save_run(labels, meta, root, name=name)                 # runs/<sample>/, replaced on re-run
    if os.path.exists(cfg.path) and not params_override:
        cfg.save(event="run", source="headless", n_objects=n, input_shape=list(src.shape), run=os.path.basename(run))
    log("%s: %d objects in %.0fs -> %s" % (name, n, time.time() - t0, run))
    return run
