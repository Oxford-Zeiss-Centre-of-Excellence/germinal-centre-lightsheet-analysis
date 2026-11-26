"""Orthogonal maximum projections of the GC (green) channel of a run, laid out as a classic orthogonal view:

    +---------+----+
    |   XY    | YZ |      XY: max over Z      YZ: max over X (z runs left -> right)
    +---------+----+      XZ: max over Y (z runs top -> bottom)
    |   XZ    |
    +---------+

Z is resampled to the XY pixel size, so all panels share one physical scale (scale bar in XY). Each panel has arrows
showing which data axis increases to the right and downwards (X red, Y green, Z blue, as in the GIFs). Two images per run:
ortho_green.png (green channel only) and ortho_labels.png (the same with one outline encircling each object: the edge of
that object's own projection, so objects overlapping in depth are each fully outlined; cyan = ok, orange = flagged by
objects.csv - the same style as montage/).
"""
import os

import numpy as np

GAP = 6                                 # px between panels
AXIS_COLORS = {"X": "#ff3030", "Y": "#40ff40", "Z": "#4070ff"}      # same convention as the GIF triad


def norm(a, lo=0.5, hi=99.8):
    l, h = np.percentile(a, [lo, hi])
    return np.clip((a.astype(np.float32) - l) / max(h - l, 1e-6), 0, 1)


def tissue_contrast(a, lo=20.0, hi=99.9, gamma=1.4):
    """0..1 display of a MIP: black at the `lo` percentile of the TISSUE pixels (Otsu foreground), white at `hi`,
    then gamma > 1. A plain min/max stretch puts all tissue autofluorescence near white (washed out)."""
    from skimage.filters import threshold_otsu
    a = a.astype(np.float32)
    fg = a[a > threshold_otsu(a)] if a.max() > a.min() else a.ravel()
    l, h = np.percentile(fg if fg.size else a, [lo, hi])
    return np.clip((a - l) / max(h - l, 1e-6), 0, 1) ** gamma


DISPLAY = {"slice": (None, 99.8, 0.6),      # (black: None = median outside the tissue | tissue percentile, white, gamma)
           "mip": (10.0, 99.8, 0.8)}       # MIP: autofluorescence summed over depth lifts the tissue -> black at p10
GREEN_MAX = 0.85                            # leave headroom so cyan / orange outlines stay visible on bright GCs


def display_contrast(a, mode="slice"):
    """0..1 display of one plane or a MIP, tissue visible and GCs bright. Tissue = Otsu on log intensity (separates the
    dark surround from tissue, not GCs from tissue); white at a high tissue percentile, gamma < 1 lifts dim tissue."""
    from skimage.filters import threshold_otsu
    a = a.astype(np.float32)
    la = np.log1p(np.maximum(a, 0))
    t = threshold_otsu(la) if la.max() > la.min() else la.max()
    fg, bg = a[la > t], a[la <= t]
    if not fg.size:
        return norm(a)
    lo_p, hi_p, gamma = DISPLAY[mode]
    lo = float(np.median(bg)) if (lo_p is None and bg.size) else float(np.percentile(fg, lo_p or 0))
    hi = float(np.percentile(fg, hi_p))
    return np.clip((a - lo) / max(hi - lo, 1e-6), 0, 1) ** gamma


def label_colors(n, seed=1):
    """n+1 RGB colours in 0..1 (row 0 = background). Hues skip green so outlines stand out on the green channel."""
    import colorsys
    rng = np.random.RandomState(seed)
    hues = (np.arange(n + 1) * 0.61803398875 + rng.uniform(0, 1)) % 1.0
    hues = np.where((hues > 0.20) & (hues < 0.45), (hues + 0.35) % 1.0, hues)       # 72-162 deg -> shifted away
    lut = np.array([colorsys.hsv_to_rgb(h, 0.85, 1.0) for h in hues], np.float32)
    lut[0] = 0
    return lut


def _resize_rows(a, n, order):
    from scipy import ndimage as ndi
    if a.shape[0] == n:
        return a
    return ndi.zoom(a, (n / float(a.shape[0]), 1), order=order, prefilter=False)


def projections(vol, labels):
    """MIPs of vol and label-id MIPs over z, y, x: ((xy, xy_l), (xz, xz_l), (yz, yz_l))."""
    return ((vol.max(0), labels.max(0)), (vol.max(1), labels.max(1)), (vol.max(2), labels.max(2)))


OK_RGB = np.array([0.0, 0.9, 1.0], np.float32)          # same colours as montage/ (cyan ok, orange flagged)
FLAG_RGB = np.array([1.0, 0.59, 0.0], np.float32)


def _silhouette_edges(labels, axis, rows=None, flagged=()):
    """(ok_edges, flag_edges) bool images of the projection along `axis`: for every object, the inner edge of its
    own projected silhouette. rows: resample the first image axis (z) to this many rows (nearest)."""
    from scipy import ndimage as ndi
    from skimage.segmentation import find_boundaries
    shape = [n for k, n in enumerate(labels.shape) if k != axis]
    s0 = 1.0 if rows is None else rows / float(shape[0])
    out_shape = (shape[0] if rows is None else rows, shape[1])
    ok, fl = np.zeros(out_shape, bool), np.zeros(out_shape, bool)
    for i, sl in enumerate(ndi.find_objects(labels), 1):
        if sl is None:
            continue
        m = (labels[sl] == i).any(axis=axis)
        r0, c0 = [x.start for k, x in enumerate(sl) if k != axis]
        if rows is not None and axis != 0:              # z is the first remaining axis: resample rows
            z0, z1 = sl[0].start, sl[0].stop
            ra, rb = int(np.floor(z0 * s0)), max(int(np.floor(z0 * s0)) + 1, int(np.ceil(z1 * s0)))
            src = np.minimum(((np.arange(ra, rb) + 0.5) / s0).astype(int) - z0, m.shape[0] - 1)
            m, r0 = m[np.clip(src, 0, m.shape[0] - 1)], ra
        e = find_boundaries(np.pad(m, 1), mode="inner")[1:-1, 1:-1]
        tgt = fl if i in flagged else ok
        tgt[r0:r0 + e.shape[0], c0:c0 + e.shape[1]] |= e[:out_shape[0] - r0, :out_shape[1] - c0]
    return ok, fl


def compose(vol, labels, voxel_um, outlines=True, flagged=()):
    """RGB uint8 orthogonal-view image: green MIPs, optionally with one outline encircling each object (the edge of
    its own projected silhouette; cyan, or orange for ids in `flagged`)."""
    xy, xz, yz = vol.max(0), vol.max(1), vol.max(2)
    nz_r = max(1, int(round(vol.shape[0] * voxel_um[0] / voxel_um[1])))       # z rows at the XY pixel size
    xz, yz = _resize_rows(xz, nz_r, 1), _resize_rows(yz, nz_r, 1).T          # (z, x), (y, z)
    flagged = set(int(i) for i in flagged)

    def panel(img, edges):
        rgb = np.zeros(img.shape + (3,), np.float32)
        rgb[..., 1] = display_contrast(img, "mip") * GREEN_MAX
        if edges is not None:
            ok, fl = edges
            rgb[ok] = OK_RGB
            rgb[fl] = FLAG_RGB
        return rgb

    e_xy = _silhouette_edges(labels, 0, flagged=flagged) if outlines else None
    e_xz = _silhouette_edges(labels, 1, nz_r, flagged) if outlines else None
    e_yz = tuple(e.T for e in _silhouette_edges(labels, 2, nz_r, flagged)) if outlines else None
    ny, nx = xy.shape
    out = np.full((ny + GAP + nz_r, nx + GAP + nz_r, 3), 0.12, np.float32)
    out[:ny, :nx] = panel(xy, e_xy)
    out[:ny, nx + GAP:] = panel(yz, e_yz)
    out[ny + GAP:, :nx] = panel(xz, e_xz)
    return (out * 255).astype(np.uint8), (ny, nx, nz_r)


def save(rgb, dims, voxel_um, path, title, legend=None):
    """Write rgb at native pixel size with a title strip, panel names, per-panel axis directions and a 1 mm bar.
    legend: [(text, rgb 0..1)] drawn as outline samples in the empty lower-right quadrant."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    ny, nx, nz_r = dims
    h, w = rgb.shape[:2]
    top, dpi = 44, 100
    fig = plt.figure(figsize=(w / float(dpi), (h + top) / float(dpi)), dpi=dpi, facecolor="black")
    ax = fig.add_axes([0, 0, 1, h / float(h + top)])
    ax.imshow(rgb, interpolation="nearest")
    ax.set_axis_off()
    fs = max(9, min(16, w // 110))
    fig.text(0.01, 1 - 0.5 * top / float(h + top), title, color="white", fontsize=fs, va="center")
    import matplotlib.patheffects as pe
    halo = [pe.withStroke(linewidth=3, foreground="black")]
    for x, y, name, (right, down) in ((8, 8, "XY  (max over Z)", "XY"), (nx + GAP + 8, 8, "YZ  (max over X)", "ZY"),
                                      (8, ny + GAP + 8, "XZ  (max over Y)", "XZ")):
        ax.text(x, y, name, color="white", fontsize=fs - 2, va="top", ha="left")
        # direction indicator: which data axis increases to the right / downwards in this panel
        L = max(30, min(70, (nz_r - 40) // 2))
        ox, oy = x + 6, y + 2 * fs + 10
        for (dx, dy, axis_name) in ((L, 0, right), (0, L, down)):
            ax.annotate("", xy=(ox + dx, oy + dy), xytext=(ox, oy), arrowprops=dict(
                arrowstyle="-|>", color=AXIS_COLORS[axis_name], lw=2.5, mutation_scale=14, path_effects=halo))
            ax.text(ox + dx + (8 if dx else 0), oy + dy + (8 if dy else 0), axis_name, color=AXIS_COLORS[axis_name],
                    fontsize=fs - 2, fontweight="bold", ha="left" if dx else "center", va="center" if dx else "top",
                    path_effects=halo)
    bar_px = 1000.0 / voxel_um[1]
    if bar_px < nx * 0.5:
        x0, y0 = nx - bar_px - 20, ny - 24
        ax.plot([x0, x0 + bar_px], [y0, y0], color="white", lw=3)
        ax.text(x0 + bar_px / 2, y0 - 6, "1 mm", color="white", fontsize=fs - 2, ha="center", va="bottom")
    if legend:
        from matplotlib.lines import Line2D
        handles = [Line2D([0], [0], color=tuple(float(c) for c in col), lw=2.5, label=text) for text, col in legend]
        leg = ax.legend(handles=handles, loc="upper left", bbox_to_anchor=(nx + GAP + 12, ny + GAP + 12),
                        bbox_transform=ax.transData, frameon=True, fontsize=fs - 2, title="Legend",
                        title_fontsize=fs - 1, labelcolor="white", facecolor="black", edgecolor="#808080",
                        handlelength=2.2, borderpad=0.8, labelspacing=0.7)
        leg.get_title().set_color("white")
    fig.savefig(path, dpi=dpi, facecolor="black")
    plt.close(fig)
    return path


def _flagged_ids(run_dir, labels, vox, meta):
    """ids flagged as non-blob shapes: from objects.csv if present, else computed like objects.csv."""
    import csv
    p = os.path.join(run_dir, "objects.csv")
    if os.path.exists(p):
        with open(p) as f:
            return [int(r["id"]) for r in csv.DictReader(f) if r["flag"] != "ok"]
    from .objects import object_rows
    mp = meta.get("method_params") or {}
    return [int(r[0]) for r in object_rows(labels, vox, float(mp.get("compact_max") or 6.0),
                                            float(mp.get("elong_max", 4.0))) if r[-1] != "ok"]


def render(run_dir, raw_path, out_dir=None, title="", log=None):
    """ortho_green.png + ortho_labels.png for a run folder; returns their paths."""
    from .. import runs
    from .grid import raw_on_grid
    labels, meta = runs.load_run(run_dir)
    vol = raw_on_grid(raw_path, labels, meta, log=log)
    vox = meta["voxel_um_zyx"]
    out_dir = out_dir or run_dir
    os.makedirs(out_dir, exist_ok=True)
    head = "%s%s: %d objects | grid %s | voxel %.2f x %.2f x %.2f um (z,y,x)" % (
        title + " - " if title else "", meta["method"], meta["n_objects"], "x".join(map(str, labels.shape)), *vox)
    flagged = _flagged_ids(run_dir, labels, vox, meta)
    paths = []
    n_flag = len(set(flagged))
    legend = [("GC outline (n = %d)" % (meta["n_objects"] - n_flag), OK_RGB),
              ("flagged: non-blob shape (n = %d)" % n_flag, FLAG_RGB),
              ("green: GC channel, max projection", np.array([0.0, 0.8, 0.0])),
              ("ids / flags: objects.csv", np.array([0.12, 0.12, 0.12]))]
    for outlines, name, what in ((False, "ortho_green.png", "GC channel"),
                                 (True, "ortho_labels.png", "GC channel + one outline per GC")):
        rgb, dims = compose(vol, labels, vox, outlines, flagged)
        paths.append(save(rgb, dims, vox, os.path.join(out_dir, name), "%s | %s" % (head, what),
                          legend if outlines else None))
        if log:
            log("wrote " + paths[-1])
    return paths
