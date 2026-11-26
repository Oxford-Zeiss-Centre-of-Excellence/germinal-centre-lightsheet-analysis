"""Minimal ImageJ ROI encoder (no extra dependency): sub-pixel polygon ROIs with a name, a hyperstack position and a
stroke colour, packed into a ROI-Manager zip (File > Open, or ROI Manager > More > Open).

Binary layout follows ImageJ's ij/io/RoiEncoder / RoiDecoder (big-endian): a 64-byte header, int coordinates
relative to the bounds, float (sub-pixel, absolute) coordinates, then the 64-byte header2 with the C/Z/T position and
the name (UTF-16BE).
"""
import struct
import zipfile

import numpy as np

VERSION = 228
POLYGON = 0
SUB_PIXEL_RESOLUTION = 128


def encode_polygon(xs, ys, name, z=0, c=0, t=0, stroke_argb=None):
    """Bytes of one ImageJ polygon ROI. xs, ys: float pixel coordinates (ImageJ convention: pixel (i, j) covers
    x in [j, j+1)); z, c, t: 1-based hyperstack position, 0 = all."""
    xs = np.asarray(xs, np.float64)
    ys = np.asarray(ys, np.float64)
    n = len(xs)
    left, top = int(np.floor(xs.min())), int(np.floor(ys.min()))
    right, bottom = int(np.ceil(xs.max())), int(np.ceil(ys.max()))
    hdr = bytearray(64)
    hdr[0:4] = b"Iout"
    struct.pack_into(">hBx4hH", hdr, 4, VERSION, POLYGON, top, left, bottom, right, n)
    if stroke_argb is not None:
        struct.pack_into(">I", hdr, 40, stroke_argb & 0xFFFFFFFF)
    struct.pack_into(">H", hdr, 50, SUB_PIXEL_RESOLUTION)
    xi = np.clip(np.rint(xs) - left, -32768, 32767).astype(">i2")
    yi = np.clip(np.rint(ys) - top, -32768, 32767).astype(">i2")
    coords = xi.tobytes() + yi.tobytes() + xs.astype(">f4").tobytes() + ys.astype(">f4").tobytes()
    hdr2_off = 64 + len(coords)
    struct.pack_into(">i", hdr, 60, hdr2_off)
    nm = name.encode("utf-16-be")
    hdr2 = bytearray(64)
    struct.pack_into(">iiiii", hdr2, 4, c, z, t, hdr2_off + 64, len(name))
    return bytes(hdr) + coords + bytes(hdr2) + nm


def outlines_2d(mask):
    """Outer outline polygons [(xs, ys)] of each connected piece of a 2-D mask (holes filled), in ImageJ pixel
    coordinates, largest piece first."""
    from scipy import ndimage as ndi
    from skimage.measure import find_contours
    lab, n = ndi.label(ndi.binary_fill_holes(mask))
    out = []
    for k in range(1, n + 1):
        cs = find_contours(np.pad(lab == k, 1).astype(np.float32), 0.5)
        if not cs:
            continue
        c = max(cs, key=len)[:-1]                     # closed contour: drop the repeated last point
        if len(c) < 3:
            continue
        out.append((c[:, 1] - 1 + 0.5, c[:, 0] - 1 + 0.5, int((lab == k).sum())))
    out.sort(key=lambda t: -t[2])
    return [(x, y) for x, y, _ in out]


def write_zip(path, rois):
    """rois: iterable of (name, roi bytes) -> ROI-Manager zip."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in rois:
            z.writestr(name + ".roi", data)
    return path
