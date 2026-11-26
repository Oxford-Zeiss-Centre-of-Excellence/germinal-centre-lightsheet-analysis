"""Subsampled, calibrated 3D TIFFs of a run for Fiji: fiji_image.tif (GC + reference, composite) + fiji_labels.tif,
plus fiji_roi.zip (ROI Manager: one outline per GC per z-slice, named GC<id>-z<slice>, on the fiji_image.tif grid).

Reads only the run folder and the raw data it points to. The subsampling factor per axis is chosen so the image file
stays under `max_mb`, with output voxels as close to isotropic as integer factors allow. Image
channels are block means on the run's label grid; labels are sampled at block centres (ids stay intact). Both files
are uncompressed ImageJ hyperstacks (open fast, also as a virtual stack) and carry the voxel size in um, so Fiji's
Analyze / 3D Objects Counter report um. Use the run's labels.tif / objects.csv for the reported volumes: the
subsampled labels are for viewing.
"""
import os

import numpy as np

from .. import ops


def factors_for(shape, voxel_um, max_voxels):
    """Integer bin factors (z, y, x) with prod(ceil(shape / f)) <= max_voxels and output voxels as close to isotropic
    as the integers allow: f_i = round(s / voxel_i) for the smallest target voxel size s that fits."""
    def n(ff):
        return int(np.prod([-(-sh // k) for sh, k in zip(shape, ff)]))

    s = float(min(voxel_um))
    while True:
        f = tuple(max(1, int(round(s / v))) for v in voxel_um)
        if n(f) <= max_voxels:
            return f
        s *= 1.02


def subsample_labels(labels, f):
    idx = [np.minimum(np.arange(-(-s // k)) * k + k // 2, s - 1) for s, k in zip(labels.shape, f)]
    return labels[idx[0]][:, idx[1]][:, :, idx[2]]


def _label_lut(seed=7):
    rs = np.random.RandomState(seed)
    lut = rs.randint(60, 256, (3, 256)).astype(np.uint8)
    lut[:, 0] = 0
    return lut


OK_ARGB, FLAG_ARGB = 0xFF00E5FF, 0xFFFF9600            # cyan ok / orange flagged, as in ortho_labels + montage


def write_rois(lab, path, flagged=()):
    """fiji_roi.zip: for every label in `lab` (Z, Y, X) and every z-slice it occupies, one sub-pixel polygon per
    connected piece (holes filled), named GC<id>-z<slice>[b, c, ...], positioned on that slice for all channels.
    Returns (path, number of ROIs, number of labels with ROIs)."""
    from scipy import ndimage as ndi
    from .imagej_roi import encode_polygon, outlines_2d, write_zip
    flagged = set(int(i) for i in flagged)
    rois, n_obj = [], 0
    for i, sl in enumerate(ndi.find_objects(lab), 1):
        if sl is None:
            continue
        n_obj += 1
        col = FLAG_ARGB if i in flagged else OK_ARGB
        for z in range(sl[0].start, sl[0].stop):
            m = lab[z, sl[1], sl[2]] == i
            for k, (xs, ys) in enumerate(outlines_2d(m)):
                name = "GC%04d-z%03d%s" % (i, z + 1, "" if k == 0 else chr(ord("a") + min(k, 25)))
                rois.append((name, encode_polygon(xs + sl[2].start, ys + sl[1].start, name, z=z + 1, c=0, t=0,
                                                  stroke_argb=col)))
    write_zip(path, rois)
    return path, len(rois), n_obj


def render(run_dir, raw_path, out_dir=None, max_mb=1000.0, log=None):
    """Write fiji_image.tif + fiji_labels.tif + fiji_roi.zip into the run folder; returns their paths."""
    import tifffile
    from .. import runs
    from .grid import raw_on_grid
    labels, meta = runs.load_run(run_dir)
    vox = [float(v) for v in meta["voxel_um_zyx"]]
    roles = [r for r in ("gc", "ref") if r in (meta.get("channels_0based") or {})] or ["gc"]
    f = factors_for(labels.shape, vox, int(max_mb * 1e6 / (2 * len(roles))))
    out_vox = [v * k for v, k in zip(vox, f)]
    chans = []
    for r in roles:
        a = raw_on_grid(raw_path, labels, meta, role=r, log=log)
        chans.append(np.clip(np.rint(ops.bin_block_p(a, f)), 0, 65535).astype(np.uint16))
        del a
    img = np.stack(chans, axis=1)                                  # Z C Y X
    lab = subsample_labels(labels, f)
    lab = lab.astype(np.uint16 if lab.max() < 65535 else np.uint32)
    out_dir = out_dir or run_dir
    res = (1.0 / out_vox[2], 1.0 / out_vox[1])
    green = np.zeros((3, 256), np.uint8)
    green[1] = np.arange(256)
    magenta = np.zeros((3, 256), np.uint8)
    magenta[0] = magenta[2] = np.arange(256)
    ranges = []
    for c in chans:
        lo, hi = np.percentile(c[:: max(1, c.shape[0] // 32)], [1, 99.8])
        ranges += [float(lo), float(hi)]
    p_img = os.path.join(out_dir, "fiji_image.tif")
    tifffile.imwrite(p_img, img, imagej=True, resolution=res,
                     metadata={"axes": "ZCYX", "spacing": out_vox[0], "unit": "um", "mode": "composite",
                               "Ranges": tuple(ranges), "LUTs": [green, magenta][:len(chans)],
                               "Labels": [r.upper() + " channel" for r in roles]})
    p_lab = os.path.join(out_dir, "fiji_labels.tif")
    if lab.dtype == np.uint16:
        tifffile.imwrite(p_lab, lab, imagej=True, resolution=res,
                         metadata={"axes": "ZYX", "spacing": out_vox[0], "unit": "um", "LUTs": [_label_lut()]})
    else:
        tifffile.imwrite(p_lab, lab)
    from .ortho import _flagged_ids
    p_roi, n_roi, n_obj = write_rois(lab, os.path.join(out_dir, "fiji_roi.zip"),
                                     _flagged_ids(run_dir, labels, vox, meta))
    if log:
        log("wrote %s + %s: %s grid, factors %s, voxel %.2f x %.2f x %.2f um, %.0f + %.0f MB"
            % (p_img, os.path.basename(p_lab), "x".join(map(str, lab.shape)), f, out_vox[0], out_vox[1], out_vox[2],
               os.path.getsize(p_img) / 1e6, os.path.getsize(p_lab) / 1e6))
        log("wrote %s: %d ROIs for %d of %d GCs (GCs smaller than one subsampled voxel have none)"
            % (p_roi, n_roi, n_obj, int(meta["n_objects"])))
    return p_img, p_lab, p_roi
