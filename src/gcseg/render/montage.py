"""Per-GC QA montage: montage/montage_NNN.png, 10 x 10 tiles per image, one segmented object per tile.

Each tile is a fixed-size XY box (default 400 x 400 um) centred on one object: the GC channel's maximum projection
over the object's own z-range (+/- `margin_um`), contrast-stretched per tile, with that object's outline (cyan = ok,
orange = flagged by the objects.csv shape measures). An object wider than the box gets a larger box, scaled down to
the tile and marked "scaled". Caption: id, volume (mm3), flag. Tiles are sorted by volume, largest first.
Reads only the run folder and the raw data it points to.
"""
import glob
import os

import numpy as np
from scipy import ndimage as ndi

OK_RGB = (0, 230, 255)
FLAG_RGB = (255, 150, 0)


def _tile(raw, labels, i, sl, vox, box_um, margin_um, px):
    """(rgb tile px x px, scaled?) for object i with bounding box sl."""
    from PIL import Image
    from skimage.segmentation import find_boundaries
    mz = int(round(margin_um / vox[0]))
    z0, z1 = max(0, sl[0].start - mz), min(labels.shape[0], sl[0].stop + mz)
    cy, cx = [(s.start + s.stop - 1) / 2.0 for s in sl[1:]]
    ext = max((sl[1].stop - sl[1].start) * vox[1], (sl[2].stop - sl[2].start) * vox[2]) + 2 * margin_um
    side_um = max(box_um, ext)
    h = int(round(side_um / vox[1] / 2.0))
    y0, x0 = int(round(cy)) - h, int(round(cx)) - h
    n = 2 * h + 1
    img = np.zeros((n, n), np.float32)
    msk = np.zeros((n, n), bool)
    ys, xs = slice(max(0, y0), min(labels.shape[1], y0 + n)), slice(max(0, x0), min(labels.shape[2], x0 + n))
    ty, tx = slice(ys.start - y0, ys.stop - y0), slice(xs.start - x0, xs.stop - x0)
    img[ty, tx] = raw[z0:z1, ys, xs].max(axis=0)
    msk[ty, tx] = (labels[z0:z1, ys, xs] == i).any(axis=0)
    inside = img[ty, tx]
    lo, hi = np.percentile(inside, [1, 99.8]) if inside.size else (0.0, 1.0)
    g = np.clip((img - lo) / max(hi - lo, 1e-6), 0, 1)
    g8 = (g * 255).astype(np.uint8)
    t = np.asarray(Image.fromarray(g8).resize((px, px), Image.BILINEAR))
    m = np.asarray(Image.fromarray(msk.astype(np.uint8) * 255).resize((px, px), Image.NEAREST)) > 0
    rgb = np.repeat(t[..., None], 3, axis=2)
    b = find_boundaries(m, mode="inner")
    b = ndi.binary_dilation(b, iterations=1) & ~ndi.binary_erosion(m, iterations=2) if b.any() else b
    return rgb, b, side_um > box_um


def render(run_dir, raw_path, out_dir=None, box_um=400.0, margin_um=20.0, grid=10, tile_px=128, log=None):
    """Write montage/montage_NNN.png for a run folder; returns their paths."""
    from PIL import Image, ImageDraw, ImageFont
    from .. import runs
    from .grid import raw_on_grid
    from .objects import object_rows
    labels, meta = runs.load_run(run_dir)
    vox = [float(v) for v in meta["voxel_um_zyx"]]
    p = meta.get("method_params") or {}
    rows = object_rows(labels, vox, float(p.get("compact_max") or 6.0), float(p.get("elong_max", 4.0)))
    rows.sort(key=lambda r: -r[1])
    objs = ndi.find_objects(labels)
    raw = raw_on_grid(raw_path, labels, meta, role="gc", log=log)
    out_dir = os.path.join(out_dir or run_dir, "montage")
    os.makedirs(out_dir, exist_ok=True)
    for old in glob.glob(os.path.join(out_dir, "montage_*.png")):   # no stale pages from a previous render
        os.remove(old)
    try:
        font = ImageFont.load_default(size=11)
    except TypeError:                                    # Pillow < 10.1: fixed-size bitmap font
        font = ImageFont.load_default()
    cap, head, per = 26, 22, grid * grid
    pages = max(1, -(-len(rows) // per))
    sample = meta.get("sample") or os.path.basename(run_dir)
    paths = []
    for pg in range(pages):
        chunk = rows[pg * per:(pg + 1) * per]
        W, H = grid * tile_px, head + grid * (tile_px + cap)
        canvas = Image.new("RGB", (W, H), (0, 0, 0))
        draw = ImageDraw.Draw(canvas)
        draw.text((4, 4), "%s - %s | objects %d-%d of %d (largest first) | tile %d um, MIP over each GC's z-range "
                  "+/- %d um | cyan ok, orange flagged" % (sample, meta.get("method", ""), pg * per + 1,
                                                          pg * per + len(chunk), len(rows), box_um, margin_um),
                  fill=(230, 230, 230), font=font)
        for k, r in enumerate(chunk):
            i, vol, flag = int(r[0]), r[1], r[-1]
            rgb, b, scaled = _tile(raw, labels, i, objs[i - 1], vox, box_um, margin_um, tile_px)
            rgb = rgb.copy()
            rgb[b] = OK_RGB if flag == "ok" else FLAG_RGB
            x, y = (k % grid) * tile_px, head + (k // grid) * (tile_px + cap)
            canvas.paste(Image.fromarray(rgb), (x, y))
            col = (255, 255, 255) if flag == "ok" else FLAG_RGB
            draw.text((x + 2, y + tile_px), "#%d  %.4f mm3" % (i, vol / 1e9), fill=col, font=font)
            extra = " ".join(t for t in ("" if flag == "ok" else flag, "scaled" if scaled else "") if t)
            if extra:
                draw.text((x + 2, y + tile_px + 12), extra, fill=col, font=font)
            draw.rectangle([x, y, x + tile_px - 1, y + tile_px - 1], outline=(60, 60, 60))
        path = os.path.join(out_dir, "montage_%03d.png" % (pg + 1))
        canvas.save(path)
        paths.append(path)
        if log:
            log("wrote %s (%d tiles)" % (path, len(chunk)))
    return paths
