"""Sample a raw channel onto a run's label grid (nearest), so renderers never hold a full-resolution volume."""
import numpy as np


def raw_index(n, start, step_input, input_um, raw_um, raw_n):
    """Raw index of label-grid positions 0..n-1. The label grid starts at `start` in the analysed input grid (crop
    offset, in input voxels), each label voxel spans `step_input` input voxels, and one input voxel is
    input_um / raw_um raw voxels (arivis Input ROI scaling, or a different OME-Zarr level)."""
    r = (start + (np.arange(n) + 0.5) * step_input) * (input_um / raw_um)
    return np.clip(r.astype(int), 0, raw_n - 1)


def label_to_raw(labels_shape, meta, raw_shape, raw_voxel_um):
    """(zi, yi, xi) raw indices for each label-grid axis. Runs without geometry are assumed to cover the stack."""
    if "input_voxel_um_zyx" in meta and raw_voxel_um:
        b, iv, f = meta["input_bounds"], meta["input_voxel_um_zyx"], meta["bin_factors_zyx"]
        return tuple(raw_index(n, b[ax][0], f[i], iv[i], raw_voxel_um[i], raw_shape[i])
                     for i, (n, ax) in enumerate(zip(labels_shape, "zyx")))
    return tuple(np.minimum((np.arange(n) * r / n).astype(int), r - 1) for n, r in zip(labels_shape, raw_shape))


def sample_channel(src, channel, labels_shape, meta, slab=64, log=None):
    """`src` channel (gcseg.io source: shape, voxel_um, read_slab) on the label grid, as (z, y, x) of src dtype."""
    zi, yi, xi = label_to_raw(labels_shape, meta, src.shape, src.voxel_um)
    same_y = len(yi) == src.shape[1] and (yi == np.arange(len(yi))).all()
    same_x = len(xi) == src.shape[2] and (xi == np.arange(len(xi))).all()
    out = None
    for z0 in range(int(zi.min()), int(zi.max()) + 1, slab):
        z1 = min(z0 + slab, src.shape[0])
        k = np.nonzero((zi >= z0) & (zi < z1))[0]
        if not len(k):
            continue
        a = np.asarray(src.read_slab(channel, z0, z1))[zi[k] - z0]
        if not same_y:
            a = a[:, yi]
        if not same_x:
            a = a[:, :, xi]
        if out is None:
            out = np.zeros(tuple(labels_shape), a.dtype)
        out[k] = a
        if log:
            log("sampled raw z %d-%d of %d" % (z0, z1 - 1, src.shape[0]))
    return out


def raw_on_grid(raw_path, labels, meta, role="gc", log=None):
    """Open `raw_path` at the pyramid level matching the run's grid and sample the `role` channel onto it."""
    from ..io.sources import open_for_voxel
    src = open_for_voxel(raw_path, meta["voxel_um_zyx"])
    ch = int(meta.get("channels_0based", {}).get(role, 1))
    if log:
        log("raw %s level %s shape %s voxel %s -> channel %d on grid %s"
            % (raw_path, getattr(src, "level", 0), src.shape, tuple(round(v, 3) for v in src.voxel_um), ch + 1,
               labels.shape))
    return sample_channel(src, ch, labels.shape, meta, log=log)
