"""Image stack sources for the CLI / notebooks (arivis has its own reader in its adapter).

A source exposes: shape (Z, Y, X), n_channels, voxel_um (z, y, x), read_slab(ch, z0, z1).
Requires the optional extras: tifffile (TIFF) and zarr>=3 (OME-Zarr, Python >=3.11).
"""
import os


class TiffStack:
    """ImageJ-style hyperstack, axes ZCYX (or ZYX), uncompressed -> memory-mapped."""

    def __init__(self, path):
        import tifffile
        self.path = path
        with tifffile.TiffFile(path) as tf:
            ij = tf.imagej_metadata or {}
            xres = tf.pages[0].tags["XResolution"].value
            axes = tf.series[0].axes
        xy = xres[1] / xres[0]
        z = float(ij.get("spacing", xy))
        self._a = tifffile.memmap(path)
        if axes == "ZCYX":
            self.n_channels = self._a.shape[1]
        elif axes == "ZYX":
            self.n_channels = 1
        else:
            raise ValueError("unsupported TIFF axes %r (expected ZCYX or ZYX)" % axes)
        self._has_c = axes == "ZCYX"
        self.shape = (self._a.shape[0], self._a.shape[-2], self._a.shape[-1])
        self.voxel_um = (z, xy, xy)

    def read_slab(self, ch, z0, z1):
        import numpy as np
        return np.asarray(self._a[z0:z1, ch] if self._has_c else self._a[z0:z1])


class ZarrStack:
    """OME-Zarr (NGFF 0.5, axes t,c,z,y,x) written by tools/tiff_to_zarr.py. `level` k = 2^k binned."""

    def __init__(self, path, level=0):
        import zarr
        g = zarr.open_group(path, mode="r")
        ms = g.attrs["ome"]["multiscales"][0]
        self._a = g[ms["datasets"][level]["path"]]
        sc = ms["datasets"][level]["coordinateTransformations"][0]["scale"]
        self.voxel_um = (sc[2], sc[3], sc[4])
        self.n_channels = self._a.shape[1]
        self.shape = tuple(self._a.shape[2:])
        self.level = level

    def read_slab(self, ch, z0, z1):
        return self._a[0, ch, z0:z1]


def zarr_levels(path):
    """[(level, voxel_um (z, y, x))] of an OME-Zarr pyramid, finest first."""
    import zarr
    ms = zarr.open_group(path, mode="r").attrs["ome"]["multiscales"][0]
    return [(k, tuple(d["coordinateTransformations"][0]["scale"][2:])) for k, d in enumerate(ms["datasets"])]


def is_zarr(path):
    return path.rstrip("/\\").endswith(".zarr")


def open_for_voxel(path, voxel_um):
    """Open `path` at the coarsest pyramid level that is still at least as fine as `voxel_um` (z, y, x) in XY, so a
    renderer never reads full resolution for a binned label grid. TIFFs have one level."""
    if not is_zarr(path):
        return open_stack(path)
    best = 0
    for k, v in zarr_levels(path):
        if v[1] <= voxel_um[1] * 1.01 and v[2] <= voxel_um[2] * 1.01:
            best = k
    return ZarrStack(path, best)


def open_stack(path, level=0):
    if is_zarr(path):
        return ZarrStack(path, level)
    if os.path.splitext(path)[1].lower() in (".tif", ".tiff"):
        return TiffStack(path)
    raise ValueError("unsupported input %r (.tif/.tiff or .ome.zarr)" % path)
