"""Convert light-sheet data to a sharded OME-Zarr v3 (OME-NGFF 0.5) with a 2x pyramid.

    python -m gcseg_headless to-zarr --input data/M434F.tif                 # -> data/M434F/M434F.ome.zarr
    python -m gcseg_headless to-zarr --input <slice folder> --output X.ome.zarr

Inputs:
  * ImageJ ZCYX TIFF (one file per sample; the TT26 batch).
  * Slice folder: one OME-TIFF per (channel, z) as written by the UltraII / ImSpector, file names containing
    `_C<cc>_` and `Z<zzzz>` (the MT26 batch). Voxel size from the OME-XML PhysicalSize of the first file.
Output axes t,c,z,y,x; level k = 2^k binned in z,y,x. Written to <out>.tmp and renamed when complete, so an
existing <out> is always a finished conversion (the batch runner relies on that to resume).
"""
import argparse
import glob
import os
import re
import shutil
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import tifffile

SLAB = 128      # planes per write; = shard depth at level 0, so every shard is written exactly once
LEVELS = 4
SLICE_RE = re.compile(r"_C(\d+)_.*?Z(\d+)\.ome\.tiff?$", re.IGNORECASE)


def bin2(a):
    """2x2x2 block mean on (z, y, x), dropping odd remainders."""
    z, y, x = (s - s % 2 for s in a.shape)
    a = a[:z, :y, :x].astype(np.float32)
    a = a.reshape(z // 2, 2, y // 2, 2, x // 2, 2).mean(axis=(1, 3, 5))
    return np.rint(a).astype(np.uint16)


class TiffSource(object):
    """One ImageJ ZCYX TIFF (memory-mapped)."""

    def __init__(self, path):
        with tifffile.TiffFile(path) as tf:
            ij = tf.imagej_metadata or {}
            xres = tf.pages[0].tags["XResolution"].value
        xy = xres[1] / xres[0]
        self.voxel_um = (float(ij.get("spacing", 2.0)), xy, xy)
        self.arr = tifffile.memmap(path)
        self.shape = self.arr.shape                                     # (Z, C, Y, X)
        self.labels = ["ch%d" % (c + 1) for c in range(self.shape[1])]

    def read(self, z0, z1, c):
        return np.asarray(self.arr[z0:z1, c])


def _physical_sizes(ome_xml):
    def get(k, default):
        m = re.search(r'%s="([0-9.eE+-]+)"' % k, ome_xml or "")
        return float(m.group(1)) if m else default
    return get("PhysicalSizeZ", 2.0), get("PhysicalSizeY", 1.0), get("PhysicalSizeX", 1.0)


class SliceFolderSource(object):
    """A folder of single-plane OME-TIFFs, one per (channel, z). Reads slabs with a thread pool (network shares)."""

    def __init__(self, folder, threads=16):
        files = {}
        for p in glob.glob(os.path.join(folder, "*.tif*")):
            m = SLICE_RE.search(os.path.basename(p))
            if m:
                files.setdefault(int(m.group(1)), {})[int(m.group(2))] = p
        if not files:
            raise SystemExit("no *_C<cc>_*Z<zzzz>.ome.tif slices in %s" % folder)
        chans = sorted(files)
        nz = len(files[chans[0]])
        for c in chans:
            zs = sorted(files[c])
            if len(zs) != nz or zs[0] != 0 or zs[-1] != nz - 1:
                raise SystemExit("channel C%02d of %s has %d planes (z %d..%d); expected 0..%d"
                                 % (c, folder, len(zs), zs[0], zs[-1], nz - 1))
        self.files = [[files[c][z] for z in range(nz)] for c in chans]
        with tifffile.TiffFile(self.files[0][0]) as tf:
            page = tf.pages[0]
            ny, nx = page.shape
            self.voxel_um = _physical_sizes(tf.ome_metadata)
            if page.dtype != np.uint16:
                raise SystemExit("expected uint16 slices, got %s" % page.dtype)
        self.shape = (nz, len(chans), ny, nx)
        self.labels = ["C%02d" % c for c in chans]
        self.pool = ThreadPoolExecutor(threads)

    def read(self, z0, z1, c):
        out = np.empty((z1 - z0,) + self.shape[2:], np.uint16)

        def one(i):                     # is_ome=False: each slice's OME-XML describes the WHOLE multi-file
            with tifffile.TiffFile(self.files[c][z0 + i], is_ome=False) as tf:   # series; read only this plane
                out[i] = tf.pages[0].asarray()
        list(self.pool.map(one, range(z1 - z0)))
        return out


def open_source(path):
    return SliceFolderSource(path) if os.path.isdir(path) else TiffSource(path)


def default_output(path):
    name = os.path.splitext(os.path.basename(path.rstrip("/\\")))[0]
    return os.path.join(os.path.dirname(os.path.abspath(path)), name, name + ".ome.zarr")


def set_voxel(out, voxel_um, log=print):
    """Rewrite the level scales of an existing OME-Zarr to the full-resolution voxel (z, y, x) um (wrong file
    metadata, e.g. the wrong magnification selected at acquisition). Returns True if anything changed."""
    import zarr
    g = zarr.open_group(out, mode="r+")
    ome = g.attrs["ome"]
    changed = False
    for ds in ome["multiscales"][0]["datasets"]:
        k = int(ds["path"])
        tr = ds["coordinateTransformations"][0]
        new = tr["scale"][:2] + [float(v) * 2 ** k for v in voxel_um]
        if any(abs(a - b) > 1e-6 for a, b in zip(tr["scale"], new)):
            tr["scale"], changed = new, True
    if changed:
        g.attrs["ome"] = ome
        log("%s: voxel set to %s um (z, y, x)" % (out, tuple(voxel_um)))
    return changed


def convert(path, out, name=None, z_limit=0, clevel=3, log=print, voxel_um=None):
    """Convert `path` (TIFF or slice folder) to the OME-Zarr `out`; returns (out, shape ZCYX, voxel_um zyx).
    `voxel_um` (z, y, x) overrides the voxel size read from the file."""
    import zarr
    from zarr.codecs import BloscCodec

    src = open_source(path)
    nz, nc, ny, nx = src.shape
    if z_limit:
        nz = min(nz, z_limit)
    if voxel_um and any(abs(a - b) > 1e-6 for a, b in zip(voxel_um, src.voxel_um)):
        log("%s: file voxel %s um overridden by %s" % (os.path.basename(path), src.voxel_um, tuple(voxel_um)))
    z_um, y_um, x_um = (float(v) for v in voxel_um) if voxel_um else src.voxel_um
    name = name or os.path.basename(out).split(".")[0]
    log("%s: source %s -> z %d | voxel um (z,y,x) = (%.3f, %.4f, %.4f) | channels %s"
        % (name, src.shape, nz, z_um, y_um, x_um, src.labels))
    tmp = out + ".tmp"
    if os.path.exists(tmp):
        shutil.rmtree(tmp)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    root = zarr.open_group(tmp, mode="w", zarr_format=3)
    comp = BloscCodec(cname="zstd", clevel=clevel, shuffle="bitshuffle")
    arrs, scales = [], []
    for k in range(LEVELS):
        shp = (1, nc, nz >> k, ny >> k, nx >> k)
        zc = min(32, SLAB >> k)
        arrs.append(root.create_array(str(k), shape=shp, chunks=(1, 1, zc, 256, 256),
                                      shards=(1, 1, SLAB >> k, 1024, 1024), dtype="uint16",
                                      compressors=comp, dimension_names=["t", "c", "z", "y", "x"]))
        scales.append([1, 1, z_um * 2 ** k, y_um * 2 ** k, x_um * 2 ** k])
    colours = ["00FF00", "FF0000", "0000FF", "FFFFFF"]
    root.attrs["ome"] = {
        "version": "0.5",
        "multiscales": [{
            "name": name,
            "axes": [{"name": "t", "type": "time"}, {"name": "c", "type": "channel"},
                     {"name": "z", "type": "space", "unit": "micrometer"},
                     {"name": "y", "type": "space", "unit": "micrometer"},
                     {"name": "x", "type": "space", "unit": "micrometer"}],
            "datasets": [{"path": str(k), "coordinateTransformations": [{"type": "scale", "scale": scales[k]}]}
                         for k in range(LEVELS)],
        }],
        "omero": {"channels": [{"label": lab, "color": colours[i % 4], "active": True}
                               for i, lab in enumerate(src.labels)]},
    }
    t0 = time.time()
    for z0 in range(0, nz, SLAB):
        z1 = min(z0 + SLAB, nz)
        for c in range(nc):
            lvl = src.read(z0, z1, c)
            for k in range(LEVELS):
                arrs[k][0, c, z0 >> k:(z0 >> k) + lvl.shape[0], :lvl.shape[1], :lvl.shape[2]] = lvl
                if k < LEVELS - 1:
                    lvl = bin2(lvl)
        el = time.time() - t0
        log("%s: z %d/%d  %.0fs elapsed, ~%.0fs left" % (name, z1, nz, el, el / (z1 / float(nz)) - el))
    if os.path.exists(out):
        shutil.rmtree(out)
    os.replace(tmp, out)
    sz = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(out) for f in fs)
    log("%s: done in %.0fs, %.1f GB on disk (%s)" % (name, time.time() - t0, sz / 1e9, out))
    return out, (nz, nc, ny, nx), (z_um, y_um, x_um)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="to-zarr", description=__doc__.split("\n")[0])
    ap.add_argument("--input", required=True, help="ImageJ ZCYX .tif or a folder of per-(C,Z) OME-TIFF slices")
    ap.add_argument("--output", help="default: <input dir>/<name>/<name>.ome.zarr")
    ap.add_argument("--z-limit", type=int, default=0, help="only convert the first N planes (timing test)")
    ap.add_argument("--clevel", type=int, default=3)
    a = ap.parse_args(argv)
    out = a.output or default_output(a.input)
    if a.z_limit:
        out = out.replace(".ome.zarr", ".part.ome.zarr")
    convert(a.input, out, z_limit=a.z_limit, clevel=a.clevel, log=lambda m: print(m, flush=True))


if __name__ == "__main__":
    main()
