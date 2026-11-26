"""In-plane XY slices with the outlines that cut each plane: the check that a MIP cannot give when objects are dense.

    slices_xy.png            n (default 9) XY planes spread over the z range that holds objects, 3 per row,
                             GC channel at that plane + outline of every object cut by it (cyan ok, orange flagged)
    slices/xy_z<um>.png      each plane at full grid resolution: GC channel alone (left) | with outlines (right)

Reads only the run folder and the raw data it points to (on the run's label grid).
"""
import os

import numpy as np

from .ortho import FLAG_RGB, GREEN_MAX, OK_RGB, _flagged_ids, display_contrast


def pick_planes(labels, n):
    """n z indices evenly spread between the 2nd and 98th percentile of the object-voxel z distribution."""
    per_z = np.count_nonzero(labels.reshape(labels.shape[0], -1), axis=1).astype(np.float64)
    if per_z.sum() == 0:
        return list(np.linspace(0, labels.shape[0] - 1, n).round().astype(int))
    c = np.cumsum(per_z) / per_z.sum()
    lo, hi = int(np.searchsorted(c, 0.02)), int(np.searchsorted(c, 0.98))
    return sorted(set(np.linspace(lo, hi, n).round().astype(int).tolist()))


def plane_rgb(img, lab, flagged, outlines=True):
    """RGB float image of one plane: green GC channel, plus the inner edge of every object in that plane."""
    from skimage.segmentation import find_boundaries
    rgb = np.zeros(img.shape + (3,), np.float32)
    rgb[..., 1] = display_contrast(img, "slice") * GREEN_MAX
    if outlines and lab.any():
        edge = find_boundaries(lab, mode="inner")
        fl = edge & np.isin(lab, list(flagged)) if flagged else np.zeros_like(edge)
        rgb[edge & ~fl] = OK_RGB
        rgb[fl] = FLAG_RGB
    return rgb


def render(run_dir, raw_path, out_dir=None, n=9, title="", log=None):
    """slices_xy.png + slices/xy_z<um>.png for a run folder; returns the overview path."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from PIL import Image
    from .. import runs
    from .grid import raw_on_grid
    labels, meta = runs.load_run(run_dir)
    vol = raw_on_grid(raw_path, labels, meta, log=log)
    vox = meta["voxel_um_zyx"]
    out_dir = out_dir or run_dir
    sdir = os.path.join(out_dir, "slices")
    os.makedirs(sdir, exist_ok=True)
    for f in os.listdir(sdir):                                  # planes of an earlier segmentation
        if f.startswith("xy_z") and f.endswith(".png"):
            os.remove(os.path.join(sdir, f))
    flagged = set(_flagged_ids(run_dir, labels, vox, meta))
    zs = pick_planes(labels, n)
    panels = []
    for z in zs:
        img, lab = vol[z], labels[z]
        raw, lines = plane_rgb(img, lab, flagged, False), plane_rgb(img, lab, flagged)
        gap = np.full((img.shape[0], 6, 3), 0.12, np.float32)
        Image.fromarray((np.concatenate([raw, gap, lines], 1) * 255).astype(np.uint8)).save(
            os.path.join(sdir, "xy_z%05dum.png" % int(round(z * vox[0]))))
        panels.append((z, lines, len(np.unique(lab)) - 1))
    cols = 3
    rows = -(-len(panels) // cols)
    ny, nx = labels.shape[1:]
    scale = 2 if nx > 700 else 1                                # keep the overview around 2000 px wide
    pw, ph = nx // scale, ny // scale
    top, dpi, lab_h = 40, 100, 0
    W, H = cols * pw + (cols - 1) * 6, rows * ph + (rows - 1) * 6
    canvas = np.full((H, W, 3), 0.12, np.float32)
    for k, (z, rgb, _n) in enumerate(panels):
        r, c = divmod(k, cols)
        canvas[r * (ph + 6):r * (ph + 6) + ph, c * (pw + 6):c * (pw + 6) + pw] = rgb[:ph * scale:scale, :pw * scale:scale]
    fig = plt.figure(figsize=(W / float(dpi), (H + top) / float(dpi)), dpi=dpi, facecolor="black")
    ax = fig.add_axes([0, 0, 1, H / float(H + top)])
    ax.imshow((canvas * 255).astype(np.uint8), interpolation="nearest")
    ax.set_axis_off()
    fs = max(9, min(15, W // 130))
    fig.text(0.01, 1 - 0.5 * top / float(H + top),
             "%s%s: %d objects | XY planes (single plane, not a projection) | cyan GC outline, orange flagged | "
             "full-res pairs in slices/" % (title + " - " if title else "", meta["method"], meta["n_objects"]),
             color="white", fontsize=fs, va="center")
    for k, (z, _rgb, nobj) in enumerate(panels):
        r, c = divmod(k, cols)
        ax.text(c * (pw + 6) + 8, r * (ph + 6) + 8, "z = %d um  (%d objects cut)" % (round(z * vox[0]), nobj),
                color="white", fontsize=fs - 2, va="top", ha="left",
                bbox=dict(facecolor="black", alpha=0.6, edgecolor="none", pad=2))
    bar_px = 1000.0 / vox[1] / scale
    if bar_px < pw * 0.6:
        x0, y0 = W - bar_px - 20, H - 20
        ax.plot([x0, x0 + bar_px], [y0, y0], color="white", lw=3)
        ax.text(x0 + bar_px / 2, y0 - 6, "1 mm", color="white", fontsize=fs - 2, ha="center", va="bottom")
    path = os.path.join(out_dir, "slices_xy.png")
    fig.savefig(path, dpi=dpi, facecolor="black")
    plt.close(fig)
    if log:
        log("wrote %s + %d planes in %s" % (path, len(panels), sdir))
    return path
