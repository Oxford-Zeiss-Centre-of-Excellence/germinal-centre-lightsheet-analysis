"""results.txt / results.json per run + <runs>/summary.csv across runs: GC count, GC volumes, spleen volume, ratios.

The readouts asked for: number of GCs, the volume of each GC (objects.csv) and summary statistics, and total GC
number / volume relative to the spleen. The spleen volume is the method's own tissue mask (ops.tissue_mask on both
channels) recomputed on the run's label grid; for headless runs (bin 1) that grid is the method's input, so it is the
same mask the method used. Reads only the run folder and the raw data it points to.
"""
import csv
import datetime
import glob
import json
import os

import numpy as np

from .. import ops

SUMMARY_COLUMNS = ("sample", "n_gc", "gc_volume_total_mm3", "gc_volume_median_mm3", "gc_volume_mean_mm3",
                   "gc_volume_q1_mm3", "gc_volume_q3_mm3", "gc_volume_min_mm3", "gc_volume_max_mm3",
                   "gc_eq_diameter_median_um", "spleen_volume_mm3", "gc_volume_fraction_pct", "gc_per_mm3_spleen",
                   "n_flagged", "flagged_volume_pct", "method", "run")
GROUP_COLUMNS = ("group", "project")       # only written to summary.csv when some run has them (batch manifests)


def spleen_volume_um3(raw_path, labels, meta, log=None):
    from .grid import raw_on_grid
    gc = raw_on_grid(raw_path, labels, meta, role="gc", log=log).astype(np.float32)
    ref = raw_on_grid(raw_path, labels, meta, role="ref", log=log).astype(np.float32)
    tissue = ops.tissue_mask(ref, gc, [float(v) for v in meta["voxel_um_zyx"]])
    return float(np.count_nonzero(tissue)) * float(np.prod(meta["voxel_um_zyx"]))


def _read_objects(run_dir):
    with open(os.path.join(run_dir, "objects.csv")) as f:
        return list(csv.DictReader(f))


def render(run_dir, raw_path, log=None):
    """Write results.txt + results.json into the run folder and refresh summary.csv next to it; returns the paths."""
    from .. import runs
    from . import objects
    if not os.path.exists(os.path.join(run_dir, "objects.csv")):
        objects.render(run_dir, log=log)
    labels, meta = runs.load_run(run_dir)
    rows = _read_objects(run_dir)
    v = np.array([float(r["volume_um3"]) for r in rows]) / 1e9               # mm3
    d = np.array([float(r["eq_diameter_um"]) for r in rows])
    flagged = [r for r in rows if r["flag"] != "ok"]
    spleen = spleen_volume_um3(raw_path, labels, meta, log=log) / 1e9
    n = len(rows)
    q = np.percentile(v, [25, 50, 75]) if n else np.zeros(3)
    res = {
        "sample": meta.get("sample") or os.path.basename(run_dir), "n_gc": n,
        "gc_volume_total_mm3": float(v.sum()), "gc_volume_median_mm3": float(q[1]),
        "gc_volume_mean_mm3": float(v.mean()) if n else 0.0, "gc_volume_q1_mm3": float(q[0]),
        "gc_volume_q3_mm3": float(q[2]), "gc_volume_min_mm3": float(v.min()) if n else 0.0,
        "gc_volume_max_mm3": float(v.max()) if n else 0.0,
        "gc_eq_diameter_median_um": float(np.median(d)) if n else 0.0, "spleen_volume_mm3": spleen,
        "gc_volume_fraction_pct": 100.0 * float(v.sum()) / spleen if spleen else 0.0,
        "gc_per_mm3_spleen": n / spleen if spleen else 0.0, "n_flagged": len(flagged),
        "flagged_volume_pct": 100.0 * sum(float(r["volume_um3"]) for r in flagged) / 1e9 / max(v.sum(), 1e-12),
        "method": meta.get("method", ""), "run": os.path.basename(os.path.abspath(run_dir)),
    }
    for k in GROUP_COLUMNS:                                         # batch runs: project / group from the manifest
        if meta.get(k):
            res[k] = meta[k]
    with open(os.path.join(run_dir, "results.json"), "w") as f:
        json.dump(dict(res, voxel_um_zyx=meta["voxel_um_zyx"], method_params=meta.get("method_params"),
                       source=meta.get("source"), segmented=meta.get("time")), f, indent=1)
    vox = meta["voxel_um_zyx"]
    txt = """Germinal-centre segmentation results - {sample}
=====================================================
Segmented     {segmented}   (method {method}; summary written {now})
Source        {source}
Grid voxel    {vz:.2f} x {vy:.2f} x {vx:.2f} um (z, y, x)

1. Number of GCs (tdTomato+ clusters)      {n_gc}

2. GC size (volume per GC; every GC is listed in objects.csv)
   total                                   {gc_volume_total_mm3:.4f} mm3
   median (IQR)                            {gc_volume_median_mm3:.5f} mm3 ({gc_volume_q1_mm3:.5f} - {gc_volume_q3_mm3:.5f})
   mean                                    {gc_volume_mean_mm3:.5f} mm3
   range                                   {gc_volume_min_mm3:.5f} - {gc_volume_max_mm3:.5f} mm3
   median equivalent-sphere diameter       {gc_eq_diameter_median_um:.0f} um

3. Relative to the spleen
   spleen (tissue) volume                  {spleen_volume_mm3:.2f} mm3
   total GC volume / spleen volume         {gc_volume_fraction_pct:.3f} %
   GCs per mm3 of spleen                   {gc_per_mm3_spleen:.2f}

QA     {n_flagged} GCs flagged as non-blob shapes ({flagged_volume_pct:.1f} % of GC volume): see the 'flag' column
       of objects.csv and the orange tiles in montage/.
Notes  1 mm3 = 1e9 um3. Volumes are counted on the grid above. Spleen volume = the method's tissue mask; GCs
       are searched inside it minus a {edge:.0f} um surface rim. Objects below {minv:.0f} um3 are not counted.
""".format(now=datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), segmented=meta.get("time", "?"),
           source=meta.get("source", "?"), vz=vox[0], vy=vox[1], vx=vox[2],
           edge=float((meta.get("method_params") or {}).get("edge_margin_um", 30.0)),
           minv=float((meta.get("method_params") or {}).get("min_vol_um3", 3e4)), **res)
    p_txt = os.path.join(run_dir, "results.txt")
    with open(p_txt, "w") as f:
        f.write(txt)
    p_sum = write_summary(os.path.dirname(os.path.abspath(run_dir)))
    if log:
        log("wrote %s (%d GCs, %.4f mm3, %.3f %% of a %.2f mm3 spleen) + %s"
            % (p_txt, n, res["gc_volume_total_mm3"], res["gc_volume_fraction_pct"], spleen, p_sum))
    return p_txt, p_sum


def write_summary(root):
    """<root>/summary.csv: one row per run folder that has a results.json."""
    rows = []
    for p in sorted(glob.glob(os.path.join(root, "*", "results.json"))):
        with open(p) as f:
            rows.append(json.load(f))
    path = os.path.join(root, "summary.csv")
    extra = tuple(c for c in GROUP_COLUMNS if any(r.get(c) for r in rows))
    cols = SUMMARY_COLUMNS[:1] + extra[:1] + SUMMARY_COLUMNS[1:] + extra[1:]     # sample, group, ..., run, project
    with open(path, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(cols)
        for r in rows:
            w.writerow([("%.6g" % r[c]) if isinstance(r.get(c), float) else r.get(c, "") for c in cols])
    return path
