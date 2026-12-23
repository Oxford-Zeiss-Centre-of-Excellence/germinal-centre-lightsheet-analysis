"""Cut a small, calibrated ImageJ TIFF (Z C Y X) out of an OME-Zarr; made the example sample of the documentation.

    pixi run python tools/crop_example.py IN.ome.zarr OUT.tif --z 0 256 --y 0 640 --x 0 640

Ranges are full-resolution voxels (start, stop). Include tissue edge and background: the tissue mask needs both.
Only pixels, voxel size and channel order are written, no names or paths from the source.
"""
import argparse

import numpy as np
import tifffile

from gcseg.io import open_stack


def crop(src_path, out, z, y, x):
    src = open_stack(src_path)
    for name, (a, b), n in zip("zyx", (z, y, x), src.shape):
        if not 0 <= a < b <= n:
            raise SystemExit("--%s %d %d is outside 0..%d" % (name, a, b, n))
    vol = np.stack([np.asarray(src.read_slab(c, *z))[:, y[0]:y[1], x[0]:x[1]] for c in range(src.n_channels)], axis=1)
    vz, vy, vx = src.voxel_um
    tifffile.imwrite(out, vol, imagej=True, resolution=(1 / vx, 1 / vy),
                     metadata={"spacing": vz, "unit": "um", "axes": "ZCYX"})
    return vol.shape, (vz, vy, vx)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("input")
    ap.add_argument("output")
    for k in "zyx":
        ap.add_argument("--" + k, nargs=2, type=int, required=True, metavar=("START", "STOP"))
    a = ap.parse_args()
    shape, voxel = crop(a.input, a.output, a.z, a.y, a.x)
    print("wrote %s: shape (z, c, y, x) %s, voxel (z, y, x) %s um" % (a.output, shape, voxel))
