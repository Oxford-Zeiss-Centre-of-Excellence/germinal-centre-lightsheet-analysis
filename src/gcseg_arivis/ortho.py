"""Orthogonal-projection QA image for one arivis run, from the labels the script saved itself (bridge.save_run).

    pixi run arivis-ortho --raw data/M434F.tif                  # latest run in runs/
    pixi run arivis-ortho runs/20261002-1230_gc_subtraction --raw data/M434F.tif --out data/M434F/M434F_ortho.png

The raw stack (ImageJ ZCYX TIFF) is sampled onto the label grid (nearest), so no full-resolution volume is
held in memory. Output (default data/<sample>/<sample>_<method>_ortho.png): XY/XZ/YZ maximum projections of the GC channel, plain and with the labels overlaid.
"""
import argparse
import glob
import json
import os
import sys

import numpy as np

from .bridge import RUN_ROOT


def latest_run(root=None):
    root = root or os.environ.get("GCSEG_RUN_DIR") or RUN_ROOT
    runs = sorted(d for d in glob.glob(os.path.join(root, "*")) if os.path.isfile(os.path.join(d, "run.json")))
    if not runs:
        raise SystemExit("no runs found in %s" % root)
    return runs[-1]


def _norm(a):
    lo, hi = np.percentile(a, [0.5, 99.8])
    return np.clip((a - lo) / max(hi - lo, 1e-6), 0, 1)


def _raw_index(n, start, step_input, input_um, raw_um, raw_n):
    """Raw (full-resolution TIFF) index of label-grid positions 0..n-1. The label grid starts at `start` in the
    arivis input grid (crop offset, in input voxels), each label voxel spans `step_input` input voxels, and one input
    voxel is input_um / raw_um raw voxels (Input ROI scaling)."""
    r = (start + (np.arange(n) + 0.5) * step_input) * (input_um / raw_um)
    return np.clip(r.astype(int), 0, raw_n - 1)


def projections(labels, raw, gc_channel, meta=None, raw_voxel_zyx=None):
    """MIPs over z, y, x of the raw GC channel sampled onto the label grid, and of the labels."""
    nz, ny, nx = labels.shape
    rz, ry, rx = raw.shape[0], raw.shape[-2], raw.shape[-1]
    if meta and raw_voxel_zyx and "input_voxel_um_zyx" in meta:
        b, iv, f = meta["input_bounds"], meta["input_voxel_um_zyx"], meta["bin_factors_zyx"]
        zi = _raw_index(nz, b["z"][0], f[0], iv[0], raw_voxel_zyx[0], rz)
        yi = _raw_index(ny, b["y"][0], f[1], iv[1], raw_voxel_zyx[1], ry)
        xi = _raw_index(nx, b["x"][0], f[2], iv[2], raw_voxel_zyx[2], rx)
    else:                                               # old runs: assume the labels cover the whole stack
        zi = np.minimum((np.arange(nz) * rz / nz).astype(int), rz - 1)
        yi = np.minimum((np.arange(ny) * ry / ny).astype(int), ry - 1)
        xi = np.minimum((np.arange(nx) * rx / nx).astype(int), rx - 1)
    xy_r = np.zeros((ny, nx), np.float32); xz_r = np.zeros((nz, nx), np.float32); yz_r = np.zeros((nz, ny), np.float32)
    for k, z in enumerate(zi):
        plane = np.asarray(raw[z, gc_channel] if raw.ndim == 4 else raw[z], np.float32)[yi][:, xi]
        np.maximum(xy_r, plane, out=xy_r)
        xz_r[k] = plane.max(0)
        yz_r[k] = plane.max(1)
    return (xy_r, labels.max(0)), (xz_r, labels.max(1)), (yz_r, labels.max(2))


def raw_voxel(raw_path):
    import tifffile
    with tifffile.TiffFile(raw_path) as tf:
        ij = tf.imagej_metadata or {}
        xr = tf.pages[0].tags["XResolution"].value
    xy = xr[1] / xr[0]
    return float(ij.get("spacing", xy)), xy, xy


def render(run_dir, raw_path, out=None, title=""):
    import tifffile
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from scipy import ndimage as ndi

    meta = json.load(open(os.path.join(run_dir, "run.json")))
    labels = tifffile.imread(os.path.join(run_dir, "labels.tif"))
    raw = tifffile.memmap(raw_path)
    gc_ch = int(meta.get("channels_0based", {}).get("gc", 1))
    (xy, xyl), (xz, xzl), (yz, yzl) = projections(labels, raw, gc_ch, meta, raw_voxel(raw_path))
    vz, vy, _vx = meta["voxel_um_zyx"]
    rng = np.random.RandomState(1)
    lut = rng.uniform(0.25, 1.0, (int(labels.max()) + 1, 3))
    lut[0] = 0

    def overlay(r, l):
        g = _norm(r)
        rgb = np.dstack([g] * 3)
        m = l > 0
        rgb[m] = 0.45 * rgb[m] + 0.55 * lut[l[m]]
        rgb[m & ~ndi.binary_erosion(m)] = (1.0, 1.0, 0.2)
        return g, rgb

    asp = vz / vy
    panels = [("XY (max over Z)", xy, xyl, 1.0), ("XZ (max over Y)", xz, xzl, asp), ("YZ (max over X)", yz.T, yzl.T, 1.0 / asp)]
    fig, ax = plt.subplots(2, 3, figsize=(30, 20), gridspec_kw={"width_ratios": [1.0, 1.0, 0.6]})
    for j, (name, r, l, a) in enumerate(panels):
        g, rgb = overlay(r, l)
        ax[0, j].imshow(g, aspect=a, cmap="gray"); ax[0, j].set_title("GC channel " + name, fontsize=16)
        ax[1, j].imshow(rgb, aspect=a); ax[1, j].set_title(name + " + labels", fontsize=16)
        ax[0, j].axis("off"); ax[1, j].axis("off")
    fig.suptitle("%s%s: %d objects | grid %s | voxel %.2f x %.2f x %.2f um (z,y,x) | %s" % (
        title + " - " if title else "", meta["method"], meta["n_objects"], tuple(labels.shape), vz, vy, _vx, meta["time"]),
        fontsize=18)
    fig.tight_layout()
    if not out:                                  # default: next to the sample's data, data/<sample>/<sample>_<method>_ortho.png
        sample = os.path.splitext(os.path.basename(raw_path))[0]
        folder = os.path.join(os.path.dirname(os.path.abspath(raw_path)), sample)
        os.makedirs(folder, exist_ok=True)
        out = os.path.join(folder, "%s_%s_ortho.png" % (sample, meta["method"]))
    fig.savefig(out, dpi=30)
    plt.close(fig)
    return out, meta


def main(argv=None):
    ap = argparse.ArgumentParser(prog="arivis-ortho")
    ap.add_argument("run", nargs="?", help="run folder (default: latest in runs/)")
    ap.add_argument("--raw", required=True, help="source ImageJ TIFF (ZCYX) of the analysed document")
    ap.add_argument("--out", help="output PNG (default: data/<sample>/<sample>_<method>_ortho.png next to --raw)")
    a = ap.parse_args(argv)
    run = a.run or latest_run()
    out, meta = render(run, a.raw, a.out, os.path.splitext(os.path.basename(a.raw))[0])
    print("%s: %d objects -> %s" % (run, meta["n_objects"], out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
