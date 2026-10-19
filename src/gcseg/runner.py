"""Front-end-agnostic orchestration: slab-wise read -> bin -> method -> slab-wise upsampled labels.

A front-end only supplies `read_slab(channel_index_0based, z0, z1) -> (z, y, x) array` (and a
sink for the label slabs). arivis, the CLI and notebooks all share this code path."""
from concurrent.futures import ThreadPoolExecutor

import numpy as np

import time

from . import gpu, ops
from .params import FRAMEWORK_PARAMS
from .registry import get_method


def validate_framework(given=None):
    given = dict(given or {})
    out = {p.name: p.coerce(given.pop(p.name)) if p.name in given else p.default for p in FRAMEWORK_PARAMS}
    if given:
        raise KeyError("unknown framework parameter(s): %s" % sorted(given))
    return out


def _slab(factors, slab_z):
    return max(factors[0], (int(slab_z) // factors[0]) * factors[0])    # multiple of bin_z


def segment_binned(method_name, full_shape, voxel_full_um, read_slab, channels, params=None,
                   framework=None, progress=None, log=None, parallel_reads=False):
    """Read + bin the needed channels, run the method on the binned grid.

    channels: {role: channel index (0-based)}. progress(percent 0-100) covers the first 70 %;
    the caller owns 70-100 % (writing). log(str) is an optional diagnostics sink. Returns (labels_binned, factors).
    parallel_reads: read_slab may be called from several threads at once (OME-Zarr / TIFF files; NOT the arivis
    IPC connection). Binned slabs are written straight into the preallocated volumes either way.
    """
    method = get_method(method_name)
    mp = method.validate(params)
    fw = validate_framework(framework)
    missing = [r.name for r in method.roles if r.name not in channels]
    if missing:
        raise KeyError("missing channel(s) for role(s): %s" % missing)
    nz = full_shape[0]
    voxel_full_um = (fw["voxel_z_um"] or voxel_full_um[0],
                     fw["voxel_xy_um"] or voxel_full_um[1],
                     fw["voxel_xy_um"] or voxel_full_um[2])
    factors = (fw["bin_z"], fw["bin_xy"], fw["bin_xy"])
    slab = _slab(factors, fw["slab_z"])
    voxel = tuple(v * f for v, f in zip(voxel_full_um, factors))
    workers = ops.n_workers(fw["workers"])
    nzb = -(-nz // factors[0])
    yxb = tuple(-(-n // f) for n, f in zip(full_shape[1:], factors[1:]))
    vols = {r: np.empty((nzb,) + yxb, np.float32) for r in channels}
    jobs = [(z0, min(z0 + slab, nz), role, ch) for z0 in range(0, nz, slab) for role, ch in channels.items()]
    done = [0]

    def put(z0, role, raw):                        # bin + write in place; factor 1 = plain float32 copy (same values)
        b = raw if factors == (1, 1, 1) else ops.bin_block(raw, factors)
        vols[role][z0 // factors[0]: z0 // factors[0] + b.shape[0]] = b

    def read(z0, z1, ch):
        t0 = time.time()
        raw = read_slab(ch, z0, z1)
        if log:
            log("read ch%d z%d-%d  %.1fs  (%.0f MB)" % (ch, z0, z1 - 1, time.time() - t0, raw.nbytes / 1e6))
        return raw

    def tick():
        done[0] += 1
        if progress and done[0] % len(channels) == 0:
            progress(25.0 * min(nz, (done[0] // len(channels)) * slab) / nz)   # reading + binning: 0-25 %

    # At most `cap` raw slabs are in flight (memory bound).
    cap = max(2, min(workers, 4))
    with ThreadPoolExecutor(workers) as ex:
        if parallel_reads:
            def job(j):
                z0, z1, role, ch = j
                put(z0, role, read(z0, z1, ch))
            pending = []
            for j in jobs:
                pending.append(ex.submit(job, j))
                while len(pending) >= 2 * cap:
                    pending.pop(0).result()
                    tick()
            for f in pending:
                f.result()
                tick()
        else:
            # Reads stay on THIS thread (one IPC connection is not thread-safe); binning of already-read slabs
            # overlaps the next read on a pool.
            pending = []
            for z0, z1, role, ch in jobs:
                pending.append(ex.submit(put, z0, role, read(z0, z1, ch)))
                while len(pending) > cap * len(channels):
                    pending.pop(0).result()
                    tick()
            for f in pending:
                f.result()
                tick()
    def method_progress(frac, msg=""):             # method compute: 25-70 %
        if progress:
            progress(25.0 + 45.0 * min(max(float(frac), 0.0), 1.0))
        if log:
            log("method %3.0f%% %s" % (100 * frac, msg))

    if log:
        log("binned grid %s voxel_um=%s factors=%s" % (tuple(next(iter(vols.values())).shape), voxel, factors))
    with gpu.use_gpu(fw["use_gpu"]):
        if log:
            log("compute device: %s | %d CPU worker threads" % (gpu.describe(), workers))
        labels = method.run(vols, voxel, progress=method_progress, workers=workers, **mp)
    if progress:
        progress(70.0)
    return labels, factors


def iter_fullres_labels(labels, factors, full_shape, slab_z, workers=None, prefetch=3):
    """Yield (z0, z1, labels (z1-z0, ny, nx)) upsampled to full resolution, slab by slab.
    Upsampling runs ahead of the consumer on a few threads (the consumer is usually the slow IPC writer)."""
    slab = _slab(factors, slab_z)
    nz = full_shape[0]
    rngs = [(z0, min(z0 + slab, nz)) for z0 in range(0, nz, slab)]
    w = max(1, min(ops.n_workers(workers), prefetch))
    with ThreadPoolExecutor(w) as ex:
        futs = []
        for i, (z0, z1) in enumerate(rngs):
            futs.append(ex.submit(ops.upsample_labels, labels, factors, full_shape, z0, z1))
            if len(futs) > prefetch:
                j = i - len(futs) + 1
                yield rngs[j][0], rngs[j][1], futs.pop(0).result()
        for k, fut in enumerate(futs):
            j = len(rngs) - len(futs) + k
            yield rngs[j][0], rngs[j][1], fut.result()
