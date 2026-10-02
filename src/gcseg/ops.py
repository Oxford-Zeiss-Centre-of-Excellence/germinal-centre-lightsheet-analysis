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
    logs = np.log1p(np.maximum(s, 0))
    sample = logs[:: max(1, logs.shape[0] // 64)]
    mask = logs > threshold_otsu(sample)
    del s, logs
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
    new = np.zeros(n + 1, np.int64)
    new[keep] = np.arange(1, int(keep.sum()) + 1)
    return new[lab], int(keep.sum())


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
    coarse = max(1, int(round(sigma_um / 4.0 / max(voxel_um))))
    f = tuple(max(1, int(round(coarse * max(voxel_um) / v))) for v in voxel_um)
    w = weight.astype(np.float32)
    vc = bin_block_p(vol * w, f, workers)
    wc = bin_block_p(w, f, workers)
    sig = sigma_px(sigma_um, tuple(a * b for a, b in zip(voxel_um, f)))
    num, den = ndi.gaussian_filter(vc, sig), ndi.gaussian_filter(wc, sig)
    field = num / np.maximum(den, 1e-6)
    return upsample_labels(field, f, vol.shape), upsample_labels(den, f, vol.shape)
