"""Position-encoded probe stacks for reverse-engineering / regression-testing the arivis .sis format.

    pixi run python tools/make_sis_probes.py            # writes data/sis_probe/*.tif (ImageJ hyperstacks)

Import each TIFF into arivis (default import), save as <name>.sis next to it and close the document; then
tests/adapters_arivis/test_sis_reader.py compares the decoded pixels with `truth(name)` exactly.
Every pixel value encodes where it came from, so any misplacement, rounding or dtype error is detectable.
"""
import os
import sys

import numpy as np

PROBES = {
    # name: (Z, C, Y, X, dtype)
    "sis_probe": (3, 2, 1700, 1500, "uint16"),        # the original probe (already converted, in tests/fixtures)
    "probe_big_u16": (3, 3, 4100, 4500, "uint16"),     # larger planes: more tiles, maybe more pyramid levels
    "probe_u8": (2, 4, 1800, 2000, "uint8"),
    "probe_f32": (2, 2, 1300, 1500, "float32"),
}


def truth(name):
    Z, C, Y, X, dt = PROBES[name]
    yy, xx = np.mgrid[0:Y, 0:X]
    st = np.empty((Z, C, Y, X), dt)
    for z in range(Z):
        if name == "sis_probe":
            st[z, 0] = xx + 1
            st[z, 1] = yy + 1 + 4096 * z
        elif name == "probe_big_u16":
            st[z, 0] = xx + 1                                         # 1..4500
            st[z, 1] = yy + 1                                         # 1..4100
            st[z, 2] = ((xx * 7 + yy * 13 + z * 1009) % 65521) + 1     # checksum of (x, y, z)
        elif name == "probe_u8":
            st[z, 0] = xx % 256
            st[z, 1] = xx // 256 + 16 * z                             # x high byte + z
            st[z, 2] = yy % 256
            st[z, 3] = yy // 256
        elif name == "probe_f32":
            st[z, 0] = xx + 0.25
            st[z, 1] = yy + 0.5 + 10000.0 * z
    return st


def main(out_dir="data/sis_probe", names=None):
    import tifffile
    os.makedirs(out_dir, exist_ok=True)
    for name in names or [n for n in PROBES if n != "sis_probe"]:
        st = truth(name)
        path = os.path.join(out_dir, name + ".tif")
        tifffile.imwrite(path, st, imagej=True, resolution=(1 / 2.5, 1 / 2.5),
                         metadata={"axes": "ZCYX", "spacing": 3.0, "unit": "micron"})
        print("wrote %s %s %s (%.0f MB)" % (path, st.shape, st.dtype, st.nbytes / 1e6))


if __name__ == "__main__":
    main(names=sys.argv[1:] or None)
