"""objects.csv: one row per object of a run folder (volume, position, shape), with a flag for non-blob shapes.

Reads only the run folder. Volumes are on the run's label grid (voxel size from run.json), so they are the numbers
to report; positions are in um from the analysed input's origin. Flags use the same shape measures as the
gc_subtraction shape check: compactness rho = volume / largest inscribed ball, elongation = PCA major/minor axis.
"""
import csv
import os

import numpy as np
from scipy import ndimage as ndi

from .. import ops

COLUMNS = ("id", "volume_um3", "eq_diameter_um", "z_um", "y_um", "x_um", "z0_um", "z1_um", "y0_um", "y1_um",
           "x0_um", "x1_um", "compactness", "elongation", "flag")


def object_rows(labels, voxel_um, compact_max=6.0, elong_max=4.0, workers=None):
    vox = tuple(float(v) for v in voxel_um)

    def one(item):
        i, sl = item
        m = labels[sl] == i
        vol, rho, elong = ops.shape_stats(m, vox)
        c = [s.start + float(x) for s, x in zip(sl, ndi.center_of_mass(m))]
        flag = "elongated" if elong >= elong_max else ("non-compact" if rho >= compact_max else "ok")
        box = [((s.start * v), (s.stop - 1) * v) for s, v in zip(sl, vox)]
        return (i, vol, (6.0 * vol / np.pi) ** (1.0 / 3.0), c[0] * vox[0], c[1] * vox[1], c[2] * vox[2],
                box[0][0], box[0][1], box[1][0], box[1][1], box[2][0], box[2][1], rho, elong, flag)

    items = [(i, s) for i, s in enumerate(ndi.find_objects(labels), 1) if s is not None]
    return ops.pmap_items(one, items, workers)


def render(run_dir, out_dir=None, log=None, compact_max=None, elong_max=None):
    """Write objects.csv into the run folder; returns its path. Limits default to the run's method parameters."""
    from .. import runs
    labels, meta = runs.load_run(run_dir)
    p = meta.get("method_params") or {}
    cm = compact_max if compact_max is not None else float(p.get("compact_max") or 6.0)
    em = elong_max if elong_max is not None else float(p.get("elong_max", 4.0))
    rows = object_rows(labels, meta["voxel_um_zyx"], cm, em)
    path = os.path.join(out_dir or run_dir, "objects.csv")
    with open(path, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(COLUMNS)
        for r in rows:
            w.writerow([r[0]] + ["%.9g" % x for x in r[1:-1]] + [r[-1]])
    if log:
        vol = np.array([r[1] for r in rows]) if rows else np.zeros(0)
        bad = [r for r in rows if r[-1] != "ok"]
        log("wrote %s: %d objects, total %.4g mm3, median %.4g mm3; %d flagged (%.0f%% of volume)"
            % (path, len(rows), vol.sum() / 1e9, (np.median(vol) if len(vol) else 0) / 1e9, len(bad),
               100.0 * sum(r[1] for r in bad) / max(vol.sum(), 1e-9)))
        for r in sorted(bad, key=lambda r: -r[1])[:10]:
            log("  flagged id %d %s: %.3g mm3, centre z/y/x %.0f/%.0f/%.0f um, extent z %.0f-%.0f y %.0f-%.0f x %.0f-%.0f um"
                % (r[0], r[-1], r[1] / 1e9, r[3], r[4], r[5], r[6], r[7], r[8], r[9], r[10], r[11]))
    return path
