"""Reusable array primitives (pure numpy/scipy/scikit-image). Volumes are (z, y, x)."""
import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from scipy import ndimage as ndi
from skimage.filters import threshold_otsu

from . import gpu


def bin_block(arr, factors):
    """Block-mean downsample; partial edge blocks are padded by edge replication."""
    arr = np.asarray(arr)
    pad = [(0, (-s) % f) for s, f in zip(arr.shape, factors)]
    if any(p[1] for p in pad):
        arr = np.pad(arr, pad, mode="edge")
    sz, sy, sx = arr.shape
    bz, by, bx = factors
    out = arr.reshape(sz // bz, bz, sy // by, by, sx // bx, bx).astype(np.float32)
    return out.mean(axis=(1, 3, 5), dtype=np.float32)


def upsample_labels(labels, factors, full_shape, z_start=0, z_stop=None):
    """Nearest-neighbour upsample of binned labels for full-res planes [z_start, z_stop)."""
    nz, ny, nx = full_shape
    z_stop = nz if z_stop is None else z_stop
    bz, by, bx = factors
    zi = np.minimum(np.arange(z_start, z_stop) // bz, labels.shape[0] - 1)
    yi = np.minimum(np.arange(ny) // by, labels.shape[1] - 1)
    xi = np.minimum(np.arange(nx) // bx, labels.shape[2] - 1)
    return labels[zi][:, yi][:, :, xi]


def sigma_px(sigma_um, voxel_um):
    return tuple(float(sigma_um) / v for v in voxel_um)


def background_level(vol, tissue):
    outside = vol[~tissue]
    return float(np.median(outside)) if outside.size else 0.0


def tissue_mask(ch_a, ch_b, voxel_um, edge_margin_um=0.0, workers=None):
    """Otsu (log intensity) of the summed channels, largest component, filled, optionally eroded."""
    s = gaussian_filter_p(ch_a + ch_b, sigma_px(10.0, voxel_um), workers)
    sample = np.log1p(np.maximum(s[:: max(1, s.shape[0] // 64)], 0))
    thr = threshold_otsu(sample)
    mask = np.empty(s.shape, bool)

    def above(a, b):                                # == log1p(max(s, 0)) > thr, chunked, no full-size log copy
        mask[a:b] = np.log1p(np.maximum(s[a:b], 0)) > thr

    pmap_chunks(above, s.shape[0], workers)
    del s, sample
    lab, n = ndi.label(mask)
    if n == 0:
        return mask
    sizes = np.bincount(lab.ravel())
    sizes[0] = 0
    mask = fill_holes(lab == int(np.argmax(sizes)))
    del lab
    return erode_from_surface_p(mask, voxel_um, edge_margin_um, workers)


def erode_from_surface(mask, voxel_um, margin_um):
    if margin_um <= 0:
        return mask
    dist = ndi.distance_transform_edt(np.pad(mask, 1), sampling=voxel_um)[1:-1, 1:-1, 1:-1]
    return dist > margin_um


def flatten(vol, tissue, voxel_um, bg_sigma_um, bg_level, workers=None):
    """(vol - bg) / local tissue mean (shading correction); the smooth field is computed on a coarse grid.
    Heavy per-voxel passes run z-chunked on a thread pool; results are identical to the serial version."""
    coarse = max(1, int(round(bg_sigma_um / 4.0 / max(voxel_um))))
    f = tuple(max(1, int(round(coarse * max(voxel_um) / v))) for v in voxel_um)
    n = vol.shape[0]
    v = np.empty(vol.shape, np.float32)

    def prep(a, b):
        v[a:b] = np.maximum(vol[a:b] - bg_level, 0) * tissue[a:b]

    pmap_chunks(prep, n, workers)
    vc = bin_block_p(v, f, workers)
    mc = bin_block_p(tissue.astype(np.float32), f, workers)
    sig = sigma_px(bg_sigma_um, tuple(a * b for a, b in zip(voxel_um, f)))
    local = ndi.gaussian_filter(vc, sig) / np.maximum(ndi.gaussian_filter(mc, sig), 1e-3)
    floor = 1e-3 * max(float(local.max()), 1.0)

    def divide(a, b):
        v[a:b] /= np.maximum(upsample_labels(local, f, vol.shape, a, b), floor)

    pmap_chunks(divide, n, workers)
    return v


# ---------------------------------------------------------------------------------------------
# Threading helpers. numpy / scipy.ndimage release the GIL, so plain threads give real speed-ups.
# All parallel variants are exact: z-chunks carry a halo, so results equal the serial functions.
# ---------------------------------------------------------------------------------------------
def n_workers(workers=None):
    """0 / None = auto (all cores, capped at 32)."""
    w = int(workers or 0)
    return w if w > 0 else max(1, min(32, os.cpu_count() or 1))


def chunk_ranges(n, parts, align=1):
    """Split range(n) into <= parts contiguous (a, b) ranges whose borders are multiples of `align`."""
    parts = max(1, min(int(parts), max(1, n // max(align, 1))))
    step = -(-n // parts)
    step = -(-step // align) * align
    return [(a, min(a + step, n)) for a in range(0, n, step)]


def pmap_chunks(fn, n, workers=None, align=1, oversubscribe=2):
    """Run fn(a, b) for chunks of range(n) on a thread pool; returns results in order."""
    w = n_workers(workers)
    rngs = chunk_ranges(n, w * oversubscribe, align)
    if w == 1 or len(rngs) == 1:
        return [fn(a, b) for a, b in rngs]
    with ThreadPoolExecutor(w) as ex:
        return list(ex.map(lambda r: fn(*r), rngs))


def gaussian_filter_p(vol, sigma, workers=None, truncate=4.0):
    """ndi.gaussian_filter, z-chunked with a halo of the kernel radius. GPU (cupy) when available,
    else threads. Equal to the serial result up to float32 round-off."""
    vol = np.asarray(vol)
    out = np.empty(vol.shape, np.float32 if vol.dtype != np.float64 else np.float64)
    halo = int(truncate * float(sigma[0]) + 0.5) + 1
    n = vol.shape[0]
    if gpu.available():
        cp, cnd = gpu.modules()
        step = gpu.chunk_planes(vol[0].size * 4, halo, n_arrays=3)
        for a in range(0, n, step):
            b = min(a + step, n)
            lo, hi = max(0, a - halo), min(n, b + halo)
            g = cnd.gaussian_filter(cp.asarray(vol[lo:hi], dtype=cp.float32), sigma, truncate=truncate)
            out[a:b] = g[a - lo:a - lo + (b - a)].get()
            del g
        return out

    def work(a, b):
        lo, hi = max(0, a - halo), min(n, b + halo)
        out[a:b] = ndi.gaussian_filter(vol[lo:hi], sigma, truncate=truncate)[a - lo:a - lo + (b - a)]

    pmap_chunks(work, n, workers)
    return out


def margin_ball(voxel_um, margin_um):
    """Ellipsoid structuring element of all voxel offsets within `margin_um` (anisotropic voxels).
    Eroding with it == thresholding the Euclidean distance transform at `margin_um` (exactly)."""
    r = [int(np.floor(margin_um / v)) for v in voxel_um]
    zz, yy, xx = np.ogrid[-r[0]:r[0] + 1, -r[1]:r[1] + 1, -r[2]:r[2] + 1]
    return ((zz * voxel_um[0]) ** 2 + (yy * voxel_um[1]) ** 2 + (xx * voxel_um[2]) ** 2) <= margin_um ** 2


def erode_from_surface_p(mask, voxel_um, margin_um, workers=None):
    """Voxels farther than margin_um from the background or the volume border. Same result as
    `erode_from_surface` (EDT), computed as an erosion with `margin_ball`: ~20x faster on GPU, ~2.4x on CPU."""
    if margin_um <= 0:
        return mask
    ball = margin_ball(voxel_um, margin_um)
    halo = ball.shape[0] // 2
    n = mask.shape[0]
    out = np.empty(mask.shape, bool)
    if gpu.available():
        cp, cnd = gpu.modules()
        cball = cp.asarray(ball)
        step = gpu.chunk_planes(mask[0].size, halo, n_arrays=3)
        for a in range(0, n, step):
            b = min(a + step, n)
            lo, hi = max(0, a - halo), min(n, b + halo)
            e = cnd.binary_erosion(cp.asarray(mask[lo:hi]), structure=cball, border_value=0)
            out[a:b] = e[a - lo:a - lo + (b - a)].get()
            del e
        return out

    def work(a, b):
        lo, hi = max(0, a - halo), min(n, b + halo)
        out[a:b] = ndi.binary_erosion(mask[lo:hi], structure=ball, border_value=0)[a - lo:a - lo + (b - a)]

    pmap_chunks(work, n, workers)
    return out


def fill_holes(mask):
    """== ndi.binary_fill_holes(mask) (6-connected background), via one labelling pass: background components
    that do not touch the volume border are holes. ~2x faster than scipy's iterative dilation."""
    lab, n = ndi.label(~mask)
    if n == 0:
        return mask.copy()
    border = np.unique(np.concatenate([f.ravel() for f in (lab[0], lab[-1], lab[:, 0], lab[:, -1], lab[:, :, 0], lab[:, :, -1])]))
    outside = np.zeros(n + 1, bool)
    outside[border] = True
    outside[0] = True                               # label 0 = foreground voxels
    return mask | ~outside[lab]


def label_min_size(mask, min_vox, max_vox=0):
    """ndi.label + drop components smaller than min_vox (and larger than max_vox, if > 0) + relabel 1..N,
    in one labelling pass (replaces skimage remove_small_objects followed by a second label)."""
    lab, n = ndi.label(mask)
    if n == 0:
        return lab, 0
    sizes = np.bincount(lab.ravel())
    keep = sizes >= max(1, int(min_vox))
    if max_vox and max_vox > 0:
        keep &= sizes <= int(max_vox)
    keep[0] = False
    new = np.zeros(n + 1, np.int32)                 # int32: half the memory of int64 on a full volume
    new[keep] = np.arange(1, int(keep.sum()) + 1)
    return new[lab], int(keep.sum())


def _pad_slice(sl, pad, shape):
    return tuple(slice(max(0, s.start - p), min(n, s.stop + p)) for s, p, n in zip(sl, pad, shape))


def regrow_cores(core, loose, voxel_um, max_um, workers=None):
    """Grow each `core` label into the `loose` mask/labels by at most `max_um` (nearest core wins, only the part
    connected to the core is kept). Cuts long low-contrast tails that hysteresis attaches to a compact object, while
    a sharp object edge (reached within a few voxels) is restored. Per loose object, threaded. Returns (labels, N)."""
    pad = [int(max_um / v) + 2 for v in voxel_um]

    def one(item):
        i, sl = item
        sl = _pad_slice(sl, pad, core.shape)
        m = loose[sl] == i
        c = np.where(m, core[sl], 0)
        if not c.any():
            return sl, []
        d, idx = ndi.distance_transform_edt(c == 0, sampling=voxel_um, return_indices=True)
        grown = np.where(m & (d <= max_um), c[tuple(idx)], 0)
        del d, idx
        parts = []
        for k in np.unique(c[c > 0]):
            g = grown == k
            cc, _ = ndi.label(g)
            keep = np.unique(cc[(c == k) & g])
            parts.append(np.isin(cc, keep[keep > 0]))
        return sl, parts

    out = np.zeros(core.shape, np.uint32)
    n = 0
    items = [(i, s) for i, s in enumerate(ndi.find_objects(loose), 1) if s is not None]
    for sl, parts in pmap_items(one, items, workers):
        for pk in parts:
            n += 1
            out[sl][pk] = n
    return out, n


def pmap_items(fn, items, workers=None):
    """[fn(x) for x in items] on a thread pool, results in order (scipy.ndimage releases the GIL)."""
    items = list(items)
    w = n_workers(workers)
    if w == 1 or len(items) < 2:
        return [fn(x) for x in items]
    with ThreadPoolExecutor(w) as ex:
        return list(ex.map(fn, items))


def _paint_sorted(shape, found, dtype=np.int32):
    """found: [(global flat index of the first voxel, slice, mask)] -> labels numbered in raster order of the first
    voxel (as ndi.label numbers components)."""
    found.sort(key=lambda t: t[0])
    out = np.zeros(shape, dtype)
    for n, (_g, sl, pk) in enumerate(found, 1):
        out[sl][pk] = n
    return out, len(found)


def _first_voxel(pk, sl, shape):
    first = np.unravel_index(int(np.argmax(pk)), pk.shape)
    return int(np.ravel_multi_index(tuple(int(f) + s.start for f, s in zip(first, sl)), shape))


def hysteresis_objects(feat, low, high, min_vox, workers=None):
    """== label_min_size(fill_holes(apply_hysteresis_threshold(feat, low, high)), min_vox), ids included, without
    the full-volume lookups: one 6-connected label of feat > low, kept components painted per bounding box, one
    26-connected label to group them, then hole filling + labelling + size filter per group crop (a hole is enclosed
    by a single 26-connected group; a group inside another group's cavity is swallowed by that cavity).
    Returns (labels int32, n)."""
    n = feat.shape[0]
    lowm = np.empty(feat.shape, bool)

    def thr(a, b):
        lowm[a:b] = feat[a:b] > low

    pmap_chunks(thr, n, workers)
    lab6, n6 = ndi.label(lowm)
    del lowm
    if n6 == 0:
        return np.zeros(feat.shape, np.int32), 0
    hit = gather_p(lambda a, b: lab6[a:b][feat[a:b] > high], n, workers)
    kept = np.unique(hit)
    kept = kept[kept > 0]
    del hit
    hyst = np.zeros(feat.shape, bool)
    objs = ndi.find_objects(lab6)
    for k in kept:
        sl = objs[k - 1]
        hyst[sl] |= lab6[sl] == k
    del lab6, objs
    lab26, _n26 = ndi.label(hyst, structure=np.ones((3, 3, 3), bool))
    del hyst
    mv = max(1, int(min_vox))

    def group(item):
        j, sl0 = item
        sl = _pad_slice(sl0, (1, 1, 1), feat.shape)
        m = lab26[sl] == j
        filled = fill_holes(m)
        inner = np.unique(lab26[sl][filled & ~m])
        cl, nc = ndi.label(filled)
        sizes = np.bincount(cl.ravel())
        pieces = [(_first_voxel(cl == k, sl, feat.shape), sl, cl == k) for k in range(1, nc + 1) if sizes[k] >= mv]
        return pieces, [int(x) for x in inner if x > 0]

    items = [(j, s) for j, s in enumerate(ndi.find_objects(lab26), 1) if s is not None]
    res = pmap_items(group, items, workers)
    swallowed = set(x for _p, inner in res for x in inner)
    found = [pc for (j, _s), (pieces, _i) in zip(items, res) if j not in swallowed for pc in pieces]
    del lab26
    return _paint_sorted(feat.shape, found)


def core_labels(feat, loose, low, high, min_vox, workers=None):
    """== label_min_size(fill_holes(apply_hysteresis_threshold(feat, low, high)), min_vox), ids included, for
    `low` >= the grow threshold that made `loose` (labels after fill + min size). Every core component, and every hole
    it encloses, lies inside one loose object, so the work runs per loose-object crop (threaded) instead of the full
    volume. Ids follow the global raster order of each component's first voxel, as ndi.label numbers them."""
    from skimage.filters import apply_hysteresis_threshold
    mv = max(1, int(min_vox))

    def one(item):
        i, sl = item
        sl = _pad_slice(sl, (1, 1, 1), loose.shape)
        c = apply_hysteresis_threshold(np.where(loose[sl] == i, feat[sl], -np.inf), low, high)
        if not c.any():
            return []
        cl, nc = ndi.label(fill_holes(c))
        sizes = np.bincount(cl.ravel())
        return [(_first_voxel(cl == k, sl, loose.shape), sl, cl == k) for k in range(1, nc + 1) if sizes[k] >= mv]

    items = [(i, s) for i, s in enumerate(ndi.find_objects(loose), 1) if s is not None]
    found = [pc for pieces in pmap_items(one, items, workers) for pc in pieces]
    return _paint_sorted(loose.shape, found)[0]


def shape_stats(mask, voxel_um):
    """(volume um3, volume / inscribed ball, PCA major/minor axis ratio) of one binary object."""
    vol = float(mask.sum()) * float(np.prod(voxel_um))
    r = float(ndi.distance_transform_edt(np.pad(mask, 1), sampling=voxel_um).max())
    pts = np.argwhere(mask) * np.asarray(voxel_um, float)
    if len(pts) > 3:
        ev = np.sqrt(np.maximum(np.linalg.eigvalsh(np.cov(pts.T)), 1e-6))
        elong = float(ev[-1] / ev[0])
    else:
        elong = 1.0
    return vol, vol / (4.0 / 3.0 * np.pi * max(r, 1e-6) ** 3), elong


def reshape_noncompact(lab, voxel_um, compact_max, open_um, elong_max, min_vol_um3, h_um=10.0, workers=None):
    """Compact objects (volume / inscribed ball < compact_max and PCA elongation < elong_max) are kept unchanged.
    Others (sheets, ribbons, streaks, merged clusters) are opened with a ball of radius open_um, split at necks
    (h-maxima of the distance map as watershed seeds) and each piece kept if it is >= min_vol_um3 and not elongated.
    Per object, threaded. Returns (labels 1..N, N)."""
    from skimage.morphology import h_maxima
    from skimage.segmentation import watershed
    vv = float(np.prod(voxel_um))
    pad = [int(2 * open_um / v) + 2 for v in voxel_um]

    def one(item):
        i, sl = item
        sl = _pad_slice(sl, pad, lab.shape)
        m = lab[sl] == i
        _vol, ratio, elong = shape_stats(m, voxel_um)
        if ratio < compact_max and elong < elong_max:
            return sl, [m]
        d = ndi.distance_transform_edt(m, sampling=voxel_um)
        core = d > open_um
        if not core.any():
            return sl, []                                   # thinner than 2 * open_um everywhere: sheet / streak
        opened = (ndi.distance_transform_edt(~core, sampling=voxel_um) <= open_um) & m
        ds = ndi.gaussian_filter(d, (1.0, 0.5, 0.5))
        seeds, ns = ndi.label(h_maxima(np.where(opened, ds, 0).astype(np.float32), h_um) & core)
        ws = watershed(-ds, seeds, mask=opened)
        parts = []
        for k in range(1, ns + 1):
            pk = ws == k
            if pk.sum() * vv < min_vol_um3 or shape_stats(pk, voxel_um)[2] >= elong_max:
                continue
            parts.append(pk)
        return sl, parts

    out = np.zeros(lab.shape, np.uint32)
    n = 0
    items = [(i, s) for i, s in enumerate(ndi.find_objects(lab), 1) if s is not None]
    for sl, parts in pmap_items(one, items, workers):
        for pk in parts:
            n += 1
            out[sl][pk] = n
    return out, n


def bin_block_p(arr, factors, workers=None):
    """bin_block, z-chunked on multiples of the z factor (exact)."""
    arr = np.asarray(arr)
    bz = factors[0]
    nb = -(-arr.shape[0] // bz)
    parts = pmap_chunks(lambda a, b: bin_block(arr[a * bz: min(b * bz, arr.shape[0])], factors), nb, workers)
    return np.concatenate(parts, axis=0)


def local_mean(vol, weight, voxel_um, sigma_um, workers=None):
    """Weighted Gaussian local mean  G(vol*w) / G(w), computed on a coarse grid (sigma/4 voxels) and
    upsampled back (the field is smooth by construction). Returns (field_fullgrid, support_fullgrid)."""
    field, den, f = local_mean_coarse(lambda a, b: (vol[a:b], weight[a:b]), vol.shape, voxel_um, sigma_um, workers)
    return upsample_labels(field, f, vol.shape), upsample_labels(den, f, vol.shape)


def coarse_factors(sigma_um, voxel_um):
    coarse = max(1, int(round(sigma_um / 4.0 / max(voxel_um))))
    return tuple(max(1, int(round(coarse * max(voxel_um) / v))) for v in voxel_um)


def local_mean_coarse(chunk, shape, voxel_um, sigma_um, workers=None):
    """Coarse-grid part of `local_mean`, without full-size temporaries. `chunk(a, b)` returns (vol, weight) for the
    planes [a, b) (any dtypes; the product is formed per chunk in float32 exactly as `local_mean` did on the whole
    volume). Returns (field_coarse, support_coarse, factors); upsample a z-range with `upsample_labels(.., a, b)`."""
    f = coarse_factors(sigma_um, voxel_um)
    bz = f[0]

    def work(a, b):
        v, w = chunk(a * bz, min(b * bz, shape[0]))
        w = w.astype(np.float32)
        return bin_block(v * w, f), bin_block(w, f)

    parts = pmap_chunks(work, -(-shape[0] // bz), workers)
    vc = np.concatenate([p[0] for p in parts], axis=0)
    wc = np.concatenate([p[1] for p in parts], axis=0)
    sig = sigma_px(sigma_um, tuple(a * b for a, b in zip(voxel_um, f)))
    num, den = ndi.gaussian_filter(vc, sig), ndi.gaussian_filter(wc, sig)
    return num / np.maximum(den, 1e-6), den, f


def gather_p(fn, n, workers=None):
    """Concatenate fn(a, b) (1-D arrays) over z-chunks of range(n), in order (e.g. values under a mask)."""
    return np.concatenate(pmap_chunks(fn, n, workers))
