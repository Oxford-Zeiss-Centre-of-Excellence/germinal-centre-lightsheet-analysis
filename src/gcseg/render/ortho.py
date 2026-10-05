"""Orthogonal maximum projections of the GC (green) channel of a run, laid out as a classic orthogonal view:

    +---------+----+
    |   XY    | YZ |      XY: max over Z      YZ: max over X (z runs left -> right)
    +---------+----+      XZ: max over Y (z runs top -> bottom)
    |   XZ    |
    +---------+

Z is resampled to the XY pixel size, so all panels share one physical scale (scale bar in XY). Each panel has arrows
showing which data axis increases to the right and downwards (X red, Y green, Z blue, as in the GIFs). Two images per run:
ortho_green.png (green channel only) and ortho_labels.png (the same with each object as a transparent fill in its own
colour and a solid boundary line).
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


def compose(vol, labels, voxel_um, outlines=True, lut=None, alpha=0.35, line_px=2):
    """RGB uint8 orthogonal-view image: green MIPs, optionally with each object as a transparent fill (alpha) in its
    own colour plus a solid boundary line_px wide (drawn inside the object, so neighbours never overwrite it)."""
    from skimage.segmentation import find_boundaries
    (xy, xyl), (xz, xzl), (yz, yzl) = projections(vol, labels)
    nz_r = max(1, int(round(vol.shape[0] * voxel_um[0] / voxel_um[1])))       # z rows at the XY pixel size
    xz, xzl = _resize_rows(xz, nz_r, 1), _resize_rows(xzl, nz_r, 0)
    yz, yzl = _resize_rows(yz, nz_r, 1).T, _resize_rows(yzl, nz_r, 0).T      # (y, z)
    if lut is None:
        lut = label_colors(int(labels.max()))

    def panel(img, lab):
        g = tissue_contrast(img)
        rgb = np.zeros(img.shape + (3,), np.float32)
        rgb[..., 1] = g
        if outlines:
            obj = lab > 0
            rgb[obj] = (1 - alpha) * rgb[obj] + alpha * lut[lab[obj]]
            edge, rest = np.zeros(lab.shape, bool), lab
            for _ in range(line_px):
                ring = find_boundaries(rest, mode="inner") & (rest > 0)
                edge |= ring
                rest = np.where(ring, 0, rest)
            rgb[edge] = lut[lab[edge]]
        return rgb

    ny, nx = xy.shape
    out = np.full((ny + GAP + nz_r, nx + GAP + nz_r, 3), 0.12, np.float32)
    out[:ny, :nx] = panel(xy, xyl)
    out[:ny, nx + GAP:] = panel(yz, yzl)
    out[ny + GAP:, :nx] = panel(xz, xzl)
    return (out * 255).astype(np.uint8), (ny, nx, nz_r)


def save(rgb, dims, voxel_um, path, title):
    """Write rgb at native pixel size with a title strip, panel names, per-panel axis directions and a 1 mm bar."""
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
    fig.savefig(path, dpi=dpi, facecolor="black")
    plt.close(fig)
    return path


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
    paths = []
    for outlines, name, what in ((False, "ortho_green.png", "GC channel"), (True, "ortho_labels.png", "GC channel + objects")):
        rgb, dims = compose(vol, labels, vox, outlines)
        paths.append(save(rgb, dims, vox, os.path.join(out_dir, name), "%s | %s" % (head, what)))
        if log:
            log("wrote " + paths[-1])
    return paths
