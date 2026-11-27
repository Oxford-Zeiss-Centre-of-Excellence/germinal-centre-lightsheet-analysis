"""Parameter comparison on a few samples of a project: one run folder per (setting, sample), the user picks one.

    python -m gcseg_headless sweep projects/MT26_flu.yaml --only RM-1034a RM-1034f \\
        --grid seed=4,5,6 --grid min_vol_um3=1e5,3e5

Output: <runs_root>_sweep/<setting>/<sample>/ (run folder + objects.csv + results + XY slices) and
<runs_root>_sweep/sweep_summary.csv (one row per setting x sample, baseline = the project's own runs). The sample YAMLs
are NOT changed (overrides are applied in memory); put the chosen values into the manifest `params` afterwards.
Explicitly requested comparisons only: CLAUDE.md says no parameter searches unprompted.
"""
import csv
import itertools
import json
import os

SUMMARY = ("setting", "sample", "group", "n_gc", "n_gc_sized", "gc_volume_fraction_pct", "gc_volume_total_mm3",
           "spleen_volume_mm3", "gc_eq_diameter_median_um", "n_flagged", "params", "run")


def parse_grid(items):
    """['seed=4,5', 'min_vol_um3=1e5'] -> {'seed': [4.0, 5.0], 'min_vol_um3': [100000.0]}"""
    grid = {}
    for it in items or []:
        k, _, vals = it.partition("=")
        if not vals:
            raise SystemExit("--grid expects name=v1,v2,... (got %r)" % it)
        grid[k.strip()] = [float(v) for v in vals.split(",") if v.strip()]
    return grid


def setting_name(combo):
    return "__".join("%s-%g" % (k, v) for k, v in combo.items())


def _row(setting, run_dir):
    from gcseg.render.qc import _load
    r = _load(run_dir)
    with open(os.path.join(run_dir, "run.json")) as f:
        params = json.load(f).get("method_params") or {}
    row = {k: r.get(k, "") for k in SUMMARY}
    row.update(setting=setting, params=json.dumps({k: params[k] for k in sorted(params)
                                                    if k in ("seed", "grow", "grow_core", "min_vol_um3")}),
               run=os.path.abspath(run_dir))
    return row


def write_summary(m, out_root, sample_ids):
    rows = []
    for sid in sample_ids:                                     # baseline: the project's own runs, if segmented
        d = os.path.join(m["runs_root"], sid)
        if os.path.exists(os.path.join(d, "results.json")):
            rows.append(_row("baseline", d))
    for setting in sorted(os.listdir(out_root)):
        for sid in sample_ids:
            d = os.path.join(out_root, setting, sid)
            if os.path.exists(os.path.join(d, "results.json")):
                rows.append(_row(setting, d))
    path = os.path.join(out_root, "sweep_summary.csv")
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, SUMMARY, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("%.4g" % v) if isinstance(v, float) else v for k, v in r.items()})
    return path


def run_sweep(manifest, grid, only=None, out_root=None, log=print):
    from gcseg.render import objects, results, slices
    from .batch import load_manifest, zarr_path
    from .segment import segment
    m = load_manifest(manifest)
    samples = [s for s in m["samples"] if not only or s["id"] in only]
    if only and len(samples) != len(set(only)):
        raise SystemExit("not in manifest: %s" % sorted(set(only) - set(s["id"] for s in samples)))
    if not grid:
        raise SystemExit("give at least one --grid name=v1,v2")
    out_root = out_root or m["runs_root"].rstrip("/") + "_sweep"
    combos = [dict(zip(grid, vals)) for vals in itertools.product(*grid.values())]
    log("== sweep %s: %d settings x %d samples -> %s" % (m["project"], len(combos), len(samples), out_root))
    failed = []
    for combo in combos:
        setting = setting_name(combo)
        root = os.path.join(out_root, setting)
        for s in samples:
            sid, zarr = s["id"], zarr_path(m, s)
            done = os.path.join(root, sid, "results.json")
            if os.path.exists(done) and os.path.exists(os.path.join(root, sid, "slices_xy.png")):
                log("%s / %s: done, skipped" % (setting, sid))
                continue
            log("== %s / %s" % (setting, sid))
            try:
                run = segment(zarr, root=root, log=log, params_override=combo,
                              extra_meta={"project": m["project"], "group": s.get("group"), "sweep": setting})
                objects.render(run, log=log)
                slices.render(run, zarr, title="%s  %s" % (sid, setting), log=log)
                results.render(run, zarr, log=log)
            except Exception as e:                              # keep going; reported at the end
                import traceback
                log(traceback.format_exc())
                failed.append("%s/%s: %s" % (setting, sid, e))
        write_summary(m, out_root, [s["id"] for s in samples])
    path = write_summary(m, out_root, [s["id"] for s in samples])
    log("== sweep done: %s%s" % (path, ("; FAILED %s" % failed) if failed else ""))
    return 1 if failed else 0
