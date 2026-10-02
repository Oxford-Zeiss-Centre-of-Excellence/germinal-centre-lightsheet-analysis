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


def log(msg):
    with open(LOG_PATH, "a") as f:
        f.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), msg))


def _tile(b, z0, z1):
    """Bounds3D of full-res planes [z0, z1) of the Input ROI (absolute image coordinates), as in
    ZEISS's Cellpose Python Segmenter example (create_segments(masks, tile))."""
    t = arivis_core.Bounds3D()
    t.x1, t.x2, t.y1, t.y2 = b.x1, b.x2, b.y1, b.y2
    t.z1, t.z2 = b.z1 + z0, b.z1 + z1 - 1
    return t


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
    channels, mp, fw = split_ui_values(method_name, ui_values)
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
        written = 0
        with sb.at_timepoint(t):
            for z0, z1, lab in runner.iter_fullres_labels(labels, factors, full_shape, slab_z):
                if lab.any():
                    sb.create_segments(np.ascontiguousarray(lab), _tile(b, z0, z1))
                    written += 1
                ctx.notify_progress(70.0 + 30.0 * z1 / nz)
        log("t=%d wrote %d non-empty slab(s) via create_segments (%.2f s elapsed)" % (t, written, time.time() - t_start))
    ctx.notify_progress(100.0)
