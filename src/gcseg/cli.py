"""gcseg command line.

  gcseg list
  gcseg run --input data/M434F.tif --method gc_subtraction [--param seed=1.2 ...] [--bin 4]
            [--no-fullres] [--out DIR] [--level N (zarr)]

Outputs go to the same-name folder next to the input (data/M434F/): binary masks (0/255 TIFF),
binned labels, MIP thumbnails, and a params JSON.
"""
import argparse
import json
import os
import time

import numpy as np

from . import get_method, list_methods, ops, runner
from .params import FRAMEWORK_PARAMS


def _kv(items):
    out = {}
    for s in items or []:
        k, _, v = s.partition("=")
        try:
            out[k.strip()] = float(v)
        except ValueError:
            out[k.strip()] = v
    return out


def cmd_list(_):
    for n in list_methods():
        m = get_method(n)
        print("%s  - %s" % (n, m.summary))
        print("   channels:", ", ".join("%s (default ch%d)" % (r.name, r.default_channel) for r in m.roles))
        for p in m.params:
            print("   %s%s = %r  [%s..%s]  %s" % ("(adv) " if p.advanced else "", p.name, p.default, p.min, p.max, p.description))
    print("framework params:", ", ".join("%s=%r" % (p.name, p.default) for p in FRAMEWORK_PARAMS))


def _write_tiff_stream(path, shape, slabs, voxel_um, dtype=np.uint8):
    """Slab-wise write into a memory-mapped ImageJ BigTIFF (Fiji/arivis readable)."""
    import tifffile
    mm = tifffile.memmap(path, shape=shape, dtype=dtype, bigtiff=True, imagej=True,
                         resolution=(1.0 / voxel_um[2], 1.0 / voxel_um[1]),
                         metadata={"spacing": voxel_um[0], "unit": "micron", "axes": "ZYX"})
    for z0, z1, arr in slabs:
        mm[z0:z1] = arr
    mm.flush()
    del mm
    return path


def cmd_run(a):
    from .io import open_stack
    from .viz import save_mip_overlay

    method = get_method(a.method)
    src = open_stack(a.input, a.level)
    name = os.path.basename(a.input.rstrip("/\\")).split(".")[0]
    outdir = a.out or os.path.join(os.path.dirname(os.path.abspath(a.input)), name)
    os.makedirs(outdir, exist_ok=True)
    mp = _kv(a.param)
    fw = {"bin_xy": a.bin, "bin_z": a.bin} if a.bin else {}
    fw.update(_kv(a.frame))
    roles = {r.name: int(mp.pop(r.name + "_channel", r.default_channel)) - 1 for r in method.roles}

    t0 = time.time()
    labels, factors = runner.segment_binned(a.method, src.shape, src.voxel_um, src.read_slab, roles, mp, fw)
    fwv = runner.validate_framework(fw)
    print("%s: %d objects, %.4f%% of volume, %.0fs" % (a.method, labels.max(), 100.0 * (labels > 0).mean(), time.time() - t0))
    vox_b = tuple(v * f for v, f in zip(src.voxel_um, factors))
    tag = "%s_GC_%s" % (name, a.tag) if a.tag else "%s_GC" % name

    import tifffile
    binned_mask = (labels > 0).astype(np.uint8) * 255
    tifffile.imwrite(os.path.join(outdir, tag + "_mask_bin.tif"), binned_mask, imagej=True, compression=None,
                     resolution=(1 / vox_b[2], 1 / vox_b[1]), metadata={"spacing": vox_b[0], "unit": "micron", "axes": "ZYX"})
    tifffile.imwrite(os.path.join(outdir, tag + "_labels_bin.tif"), labels.astype(np.uint16), compression=None)
    ch_for_view = roles.get("gc", next(iter(roles.values())))
    view = np.concatenate([ops.bin_block(src.read_slab(ch_for_view, z0, min(z0 + fwv["slab_z"], src.shape[0])), factors)
                           for z0 in range(0, src.shape[0], fwv["slab_z"])])
    save_mip_overlay(view, labels, vox_b, os.path.join(outdir, tag + "_MIP.png"), "%s n=%d" % (a.method, labels.max()))
    if not a.no_fullres:
        slabs = runner.iter_fullres_labels(labels, factors, src.shape, fwv["slab_z"])
        _write_tiff_stream(os.path.join(outdir, tag + "_mask.tif"), src.shape,
                           ((z0, z1, (s > 0).astype(np.uint8) * 255) for z0, z1, s in slabs), src.voxel_um)
    with open(os.path.join(outdir, tag + "_params.json"), "w") as f:
        json.dump({"method": a.method, "input": a.input, "channels_0based": roles, "params": method.validate(mp),
                   "framework": fwv, "voxel_um": src.voxel_um, "n_objects": int(labels.max())}, f, indent=1)
    print("wrote outputs to", outdir)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="gcseg")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list methods and their parameters").set_defaults(fn=cmd_list)
    r = sub.add_parser("run", help="segment a stack and write masks + thumbnails")
    r.add_argument("--input", required=True)
    r.add_argument("--method", default="gc_subtraction")
    r.add_argument("--param", action="append", help="method param or <role>_channel, e.g. seed=1.1 gc_channel=2")
    r.add_argument("--frame", action="append", help="framework param, e.g. slab_z=128")
    r.add_argument("--bin", type=int, help="shortcut for bin_xy=bin_z=N (coarse preview: 4)")
    r.add_argument("--level", type=int, default=0, help="OME-Zarr pyramid level to read")
    r.add_argument("--no-fullres", action="store_true", help="skip the (large) full-resolution mask TIFF")
    r.add_argument("--tag", default="", help="suffix for output names (e.g. preview)")
    r.add_argument("--out")
    r.set_defaults(fn=cmd_run)
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
