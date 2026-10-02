"""Runtime bridge: arivis Python Segmenter I/O <-> gcseg.runner.

Reads the Input ROI slab by slab, runs the method, and writes upsampled label slabs through
SegmentBuilder inside one at_timepoint block (arivis merges objects across slabs).
Progress: read 0-25 %, method 25-70 %, write 70-100 % (context.notify_progress, as in the
arivis example scripts). Diagnostics go to %TEMP%\\gcseg_arivis.log.
"""
import os
import tempfile
import time
import traceback

import numpy as np

import arivis_core
import arivis_operation
from gcseg import runner

from .ui_spec import split_ui_values

LOG_PATH = os.path.join(tempfile.gettempdir(), "gcseg_arivis.log")
# QA copies of each run's labels: <repo>/runs/ (gitignored) unless GCSEG_RUN_DIR is set.
RUN_ROOT = os.environ.get("GCSEG_RUN_DIR") or os.path.abspath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "runs"))


def log(msg):
    with open(LOG_PATH, "a") as f:
        f.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), msg))


def save_run(method_name, labels, factors, b, voxel_um, channels, mp, fw, n_ch):
    """Save the analysis-grid labels + run metadata for QA (orthogonal projections, object stats), independent of
    arivis's own export operations. Returns the run folder. Never raises: QA must not fail a segmentation."""
    import json
    try:
        import tifffile
        root = os.environ.get("GCSEG_RUN_DIR") or RUN_ROOT
        run = os.path.join(root, "%s_%s" % (time.strftime("%Y%m%d-%H%M%S"), method_name))
        os.makedirs(run, exist_ok=True)
        lab = labels.astype(np.uint16 if labels.max() < 65535 else np.uint32)
        tifffile.imwrite(os.path.join(run, "labels.tif"), lab, compression="zlib",
                         imagej=lab.dtype == np.uint16, metadata={"axes": "ZYX"} if lab.dtype == np.uint16 else None)
        meta = {"method": method_name, "n_objects": int(labels.max()), "labels_shape_zyx": list(lab.shape),
                "voxel_um_zyx": [float(v) for v in voxel_um], "bin_factors_zyx": list(factors),
                "input_voxel_um_zyx": [float(v) / f for v, f in zip(voxel_um, factors)],
                "input_bounds": {"x": [b.x1, b.x2], "y": [b.y1, b.y2], "z": [b.z1, b.z2], "t": [b.t1, b.t2]},
                "channels_0based": channels, "method_params": mp, "framework": fw, "channels_in_input": n_ch,
                "time": time.strftime("%Y-%m-%d %H:%M:%S")}
        with open(os.path.join(run, "run.json"), "w") as f:
            json.dump(meta, f, indent=1, default=str)
        log("QA copy of labels -> %s" % run)
        return run
    except Exception:                               # noqa: BLE001
        log("WARNING could not save QA labels: " + traceback.format_exc())
        return None


def _tile(b, z0, z1):
    """Bounds3D of full-res planes [z0, z1) of the Input ROI (absolute image coordinates), as in
    ZEISS's Cellpose Python Segmenter example (create_segments(masks, tile))."""
    t = arivis_core.Bounds3D()
    t.x1, t.x2, t.y1, t.y2 = b.x1, b.x2, b.y1, b.y2
    t.z1, t.z2 = b.z1 + z0, b.z1 + z1 - 1
    return t


def _resolve_config(method_name, config_path, inp, full_shape):
    """Explicit Config_file, else the registry entry whose data fingerprint matches this input (scaled views ok)."""
    from gcseg_studio.config import SampleConfig
    from gcseg_studio.registry import find
    path = config_path
    if not path:
        z, y, x = full_shape
        path = find((z, inp.get_channel_count(), y, x), None)
        if path:
            log("Config_file empty -> fingerprint match %s" % path)
    if not path:
        return None
    return SampleConfig(path, method_name)


def _open_studio(cfg, inp, b, full_shape, channels):
    """GC Studio on the data arivis serves (reads crops via read_imagedata). Cancel aborts the run."""
    from gcseg_studio import app
    from gcseg_studio.preview import ArrayReaderSource

    def read(ch, z0, z1, y0, y1, x0, x1, t=b.t1):
        a = inp.read_imagedata(((b.x1 + x0, b.y1 + y0, b.z1 + z0), (x1 - x0, y1 - y0, z1 - z0)), ch, t)
        return np.asarray(a).reshape(z1 - z0, y1 - y0, x1 - x0)
    ps = inp.get_pixel_size()
    src = ArrayReaderSource((full_shape[0], inp.get_channel_count(), full_shape[1], full_shape[2]), (ps.z, ps.y, ps.x), read)
    log("opening GC Studio (%s)" % cfg.path)
    if not app.edit(src, cfg, os.path.basename(cfg.path), run_mode=True):
        raise RuntimeError("GC Studio cancelled - run aborted")


def run_method(method_name, ui_values):
    try:
        _run(method_name, ui_values)
    except BaseException:                       # noqa: BLE001 - log full traceback, then let arivis see it
        log("ERROR\n" + traceback.format_exc())
        raise


def _run(method_name, ui_values):
    ctx = arivis_operation.Operation.get_context()
    inp, out = ctx.get_input(), ctx.get_output()
    b, ps = inp.get_bounds(), inp.get_pixel_size()
    nx, ny, nz = b.x2 - b.x1 + 1, b.y2 - b.y1 + 1, b.z2 - b.z1 + 1
    full_shape = (nz, ny, nx)
    voxel = (ps.z, ps.y, ps.x)
    channels, mp, fw, extra = split_ui_values(method_name, ui_values)
    cfg = _resolve_config(method_name, extra["config"], inp, full_shape)
    if cfg is not None:
        if extra["studio"]:
            _open_studio(cfg, inp, b, full_shape, channels)
            channels = {k: v - 1 for k, v in cfg.channels.items()}
        mp = dict(cfg.params)
        gpu = fw.get("use_gpu")
        fw = dict(cfg.framework)
        if gpu is not None:
            fw["use_gpu"] = gpu                                  # the panel's GPU switch wins (machine-specific)
        vox = cfg.voxel_for(full_shape, voxel)
        if vox and not (fw.get("voxel_xy_um") or fw.get("voxel_z_um")):
            fw["voxel_z_um"], fw["voxel_xy_um"] = float(vox[0]), float(vox[1])
        log("config: %s | calibration-derived voxel (z,y,x) %s" % (cfg.path, vox))
    elif extra["studio"]:
        raise RuntimeError("Open GC Studio needs a parameter file: set Config_file (or run arivis-sync, which fills it)")
    else:
        log("WARNING: no per-data YAML found (Config_file empty, no fingerprint match) -> method defaults")
    n_ch = inp.get_channel_count()
    for role, ch in channels.items():
        if not 0 <= ch < n_ch:
            raise ValueError("%s channel = %d, but the pipeline input has only %d channel(s) (Input ROI channel selection?)"
                             % (role, ch + 1, n_ch))
    slab_z = runner.validate_framework(fw)["slab_z"]
    log("input: bounds x%d-%d y%d-%d z%d-%d t%d-%d | shape(z,y,x)=%s | pixel_size(z,y,x)=%s | channels in image=%s | type=%s"
        % (b.x1, b.x2, b.y1, b.y2, b.z1, b.z2, b.t1, b.t2, full_shape, voxel, inp.get_channel_count(), inp.get_pixel_type()))
    log("params: channels(0-based)=%s method=%s framework=%s" % (channels, mp, fw))
    if voxel == (1.0, 1.0, 1.0) and not (fw.get("voxel_xy_um") or fw.get("voxel_z_um")):
        log("WARNING: pixel size is exactly 1.0 um -> image looks uncalibrated; um-based parameters will be wrong. "
            "Set adv_voxel_xy_um / adv_voxel_z_um.")
    sb = arivis_operation.SegmentBuilder.segment_builder(inp, out)
    t_start = time.time()

    for t in range(b.t1, b.t2 + 1):
        def read_slab(ch, z0, z1, t=t):
            """One slab of one channel; if arivis fails a read (seen once: server-side NullReference after ~3 min),
            retry with progressively smaller z-ranges instead of losing the whole run."""
            def one(a, b_):
                return np.asarray(inp.read_imagedata(((b.x1, b.y1, b.z1 + a), (nx, ny, b_ - a)), ch, t)).reshape(b_ - a, ny, nx)
            try:
                return one(z0, z1)
            except Exception as e:                  # noqa: BLE001
                log("WARNING read ch%d z%d-%d failed (%s); retrying in smaller pieces" % (ch, z0, z1 - 1, str(e)[:120]))
                pieces, step = [], max(1, (z1 - z0) // 4)
                for a in range(z0, z1, step):
                    last = None
                    for attempt in range(3):
                        try:
                            pieces.append(one(a, min(a + step, z1)))
                            break
                        except Exception as e2:     # noqa: BLE001
                            last = e2
                            log("WARNING retry %d for z%d failed: %s" % (attempt + 1, a, str(e2)[:120]))
                            time.sleep(1.0)
                    else:
                        raise last
                return np.concatenate(pieces, axis=0)

        labels, factors = runner.segment_binned(method_name, full_shape, voxel, read_slab, channels, mp, fw,
                                                progress=ctx.notify_progress, log=log)
        n_obj, n_vox = int(labels.max()), int((labels > 0).sum())
        log("t=%d segmented: %d objects, %d binned voxels (%.2f s elapsed)" % (t, n_obj, n_vox, time.time() - t_start))
        if cfg is not None:
            try:
                cfg.save(event="run", source="arivis", n_objects=n_obj, input_shape=list(full_shape))
            except Exception as e:                      # noqa: BLE001 - never fail a run on bookkeeping
                log("WARNING could not auto-save %s: %s" % (cfg.path, e))
        fwv = runner.validate_framework(fw)
        vox_used = (fwv["voxel_z_um"] or voxel[0], fwv["voxel_xy_um"] or voxel[1], fwv["voxel_xy_um"] or voxel[2])
        save_run(method_name, labels, factors, b, tuple(v * f for v, f in zip(vox_used, factors)), channels, mp, fw,
                 inp.get_channel_count())
        written = 0
        with sb.at_timepoint(t):
            for z0, z1, lab in runner.iter_fullres_labels(labels, factors, full_shape, slab_z):
                if lab.any():
                    sb.create_segments(np.ascontiguousarray(lab), _tile(b, z0, z1))
                    written += 1
                ctx.notify_progress(70.0 + 30.0 * z1 / nz)
        log("t=%d wrote %d non-empty slab(s) via create_segments (%.2f s elapsed)" % (t, written, time.time() - t_start))
    ctx.notify_progress(100.0)
