"""Quick-preview engine: run a method on a crop of the data (Qt- and arivis-free; used by GC Studio and tests).

A *source* exposes `shape` (z, c, y, x), `voxel_um` (z, y, x) and `read(channel, z0, z1, y0, y1, x0, x1)`.
"""
import os
import time

import numpy as np
from scipy import ndimage as ndi

from gcseg import get_method, ops


class LocalSource(object):
    """TIFF (ImageJ ZCYX), OME-Zarr (headless env) or arivis .sis (decoded directly from disk, read-only)."""

    def __init__(self, path):
        self.path = path
        low = path.lower().rstrip("\\/")
        if low.endswith(".sis"):
            from gcseg_arivis.sis import SisPlaneReader
            self._sis = SisPlaneReader(path)
            self.shape = self._sis.shape
            hdr = self._sis.doc.header()["scopes"][0].get("pixel_size_um", {})
            self.voxel_um = (hdr.get("depth", 1.0), hdr.get("height", 1.0), hdr.get("width", 1.0))
            self._cache = {}
        else:
            from gcseg.io import open_stack
            self._st = open_stack(path)
            z, y, x = self._st.shape
            self.shape = (z, self._st.n_channels, y, x)
            self.voxel_um = tuple(self._st.voxel_um)
            self._sis = None

    def read(self, ch, z0, z1, y0, y1, x0, x1):
        if self._sis is None:
            return np.asarray(self._st.read_slab(ch, z0, z1))[:, y0:y1, x0:x1]
        planes = []
        for z in range(z0, z1):
            key = (ch, z)
            if key not in self._cache:
                if len(self._cache) > 64:
                    self._cache.clear()
                self._cache[key] = self._sis.read_plane(z, ch)
            planes.append(self._cache[key][y0:y1, x0:x1])
        return np.stack(planes)


class ArrayReaderSource(object):
    """Wrap any `read(ch, z0, z1, y0, y1, x0, x1)` callable (e.g. arivis read_imagedata inside a run)."""

    def __init__(self, shape, voxel_um, read):
        self.shape, self.voxel_um, self.read = tuple(shape), tuple(voxel_um), read


def default_crop(shape, size_xy=512, size_z=48):
    """Centred crop (z0, z1, y0, y1, x0, x1) clipped to the data."""
    z, _c, y, x = shape
    def span(n, s, c=None):
        s = min(s, n)
        c = n // 2 if c is None else c
        a = int(np.clip(c - s // 2, 0, n - s))
        return a, a + s
    return span(z, size_z) + span(y, size_xy) + span(x, size_xy)


def run_preview(source, method_name, params, framework, channels_1based, crop, voxel_um=None):
    """Segment a crop. Returns dict(labels, gc, ref, voxel_um, n_objects, seconds). Everything at the analysis grid."""
    t0 = time.time()
    m = get_method(method_name)
    z0, z1, y0, y1, x0, x1 = crop
    b = (int(framework.get("bin_z", 1)), int(framework.get("bin_xy", 1)), int(framework.get("bin_xy", 1)))
    vox = list(voxel_um or source.voxel_um)                      # caller passes config.voxel_for(...) when known
    if framework.get("voxel_z_um"):
        vox[0] = float(framework["voxel_z_um"])
    if framework.get("voxel_xy_um"):
        vox[1] = vox[2] = float(framework["voxel_xy_um"])
    vols = {}
    for role, ch in channels_1based.items():
        a = source.read(int(ch) - 1, z0, z1, y0, y1, x0, x1).astype(np.float32)
        vols[role] = ops.bin_block(a, b) if b != (1, 1, 1) else a
    voxel = tuple(v * f for v, f in zip(vox, b))
    labels = m.run(vols, voxel, **m.validate(params))
    return {"labels": labels, "gc": vols.get("gc"), "ref": vols.get("ref"), "voxel_um": voxel,
            "n_objects": int(labels.max()), "seconds": time.time() - t0}


def overlay_rgb(gray, labels, color=(1.0, 0.9, 0.1)):
    """uint8 RGB of a grayscale image with label outlines."""
    g = gray.astype(np.float32)
    lo, hi = np.percentile(g, [0.5, 99.8])
    g = np.clip((g - lo) / max(hi - lo, 1e-6), 0, 1)
    rgb = np.dstack([g * 0.15, g, g * 0.15])                      # green channel look
    m = labels > 0
    edge = m & ~ndi.binary_erosion(m)
    rgb[m] = rgb[m] * 0.7 + np.array([0.25, 0.25, 0.9]) * 0.3
    rgb[edge] = color
    return (rgb * 255).astype(np.uint8)
