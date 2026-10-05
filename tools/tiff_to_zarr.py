"""Convert an ImageJ ZCYX TIFF to a sharded OME-Zarr v3 (OME-NGFF 0.5) with a 2x pyramid.

pixi run to-zarr --input data/M434F.tif [--z-limit 256]
Output: data/<name>/<name>.ome.zarr   (axes t,c,z,y,x; level k = 2^k binned in z,y,x)

Input of the headless front end (gcseg_headless; level 1 = the arivis 50 % grid) and fast crops for GC Studio.
arivis keeps reading the .sis; this needs Python >=3.11 so it lives in the `headless` pixi env.
"""
import argparse
import os
import time

import numpy as np
import tifffile
import zarr
from zarr.codecs import BloscCodec

SLAB = 128      # planes per write; = shard depth at level 0, so every shard is written exactly once
LEVELS = 4


def bin2(a):
    """2x2x2 block mean on (z, y, x), dropping odd remainders."""
    z, y, x = (s - s % 2 for s in a.shape)
    a = a[:z, :y, :x].astype(np.float32)
    a = a.reshape(z // 2, 2, y // 2, 2, x // 2, 2).mean(axis=(1, 3, 5))
    return np.rint(a).astype(np.uint16)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--z-limit", type=int, default=0, help="only convert the first N planes (timing test)")
    ap.add_argument("--clevel", type=int, default=3)
    a = ap.parse_args()

    name = os.path.splitext(os.path.basename(a.input))[0]
    outdir = os.path.join(os.path.dirname(os.path.abspath(a.input)), name)
    os.makedirs(outdir, exist_ok=True)
    out = os.path.join(outdir, name + (".part" if a.z_limit else "") + ".ome.zarr")

    with tifffile.TiffFile(a.input) as tf:
        ij = tf.imagej_metadata or {}
        xres = tf.pages[0].tags["XResolution"].value
    xy_um = xres[1] / xres[0]
    z_um = float(ij.get("spacing", 2.0))
    src = tifffile.memmap(a.input)                         # (Z, C, Y, X)
    nz, nc, ny, nx = src.shape
    if a.z_limit:
        nz = min(nz, a.z_limit)
    print("source", src.shape, "-> converting z =", nz, "| voxel um (z,y,x) =", (z_um, xy_um, xy_um))

    root = zarr.open_group(out, mode="w", zarr_format=3)
    comp = BloscCodec(cname="zstd", clevel=a.clevel, shuffle="bitshuffle")
    arrs, scales = [], []
    for k in range(LEVELS):
        shp = (1, nc, nz >> k, ny >> k, nx >> k)
        zc = min(32, SLAB >> k)
        chunks = (1, 1, zc, 256, 256)
        shards = (1, 1, SLAB >> k, 1024, 1024)
        arrs.append(root.create_array(str(k), shape=shp, chunks=chunks, shards=shards, dtype="uint16",
                                      compressors=comp, dimension_names=["t", "c", "z", "y", "x"]))
        scales.append([1, 1, z_um * 2 ** k, xy_um * 2 ** k, xy_um * 2 ** k])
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
        "omero": {"channels": [{"label": "ch1 (568 red)", "color": "FF0000", "active": True},
                               {"label": "ch2 (GC green)", "color": "00FF00", "active": True}]},
    }

    t0 = time.time()
    for z0 in range(0, nz, SLAB):
        z1 = min(z0 + SLAB, nz)
        for c in range(nc):
            lvl = np.asarray(src[z0:z1, c])
            for k in range(LEVELS):
                arrs[k][0, c, z0 >> k:(z0 >> k) + lvl.shape[0], :lvl.shape[1], :lvl.shape[2]] = lvl
                if k < LEVELS - 1:
                    lvl = bin2(lvl)
        done = z1 / nz
        el = time.time() - t0
        print("z %d/%d  %.0fs elapsed, ~%.0fs left" % (z1, nz, el, el / done - el), flush=True)

    sz = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(out) for f in fs)
    print("done: %.1f GB on disk (%s)" % (sz / 1e9, out))


if __name__ == "__main__":
    main()
