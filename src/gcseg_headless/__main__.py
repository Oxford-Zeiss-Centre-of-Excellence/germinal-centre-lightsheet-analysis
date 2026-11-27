"""Headless pipeline: segment from OME-Zarr, then QA renderings, all without a GUI.

    python -m gcseg_headless segment data/M434F/M434F.ome.zarr [--level 1] [--bin N]
    python -m gcseg_headless ortho  [RUN] [--raw DATA]               # ortho_green.png, ortho_labels.png
    python -m gcseg_headless render [RUN] [--raw DATA] [--modes volume,surfaces] [--frames 72] [--size 600x900]
    python -m gcseg_headless slices [RUN] [--raw DATA] [--n 9]        # slices_xy.png + slices/: XY planes + outlines
    python -m gcseg_headless objects [RUN]                            # objects.csv (volume, position, shape flag)
    python -m gcseg_headless fiji   [RUN] [--raw DATA] [--max-mb 1000] # subsampled fiji_image.tif + fiji_labels.tif
    python -m gcseg_headless montage [RUN] [--raw DATA]               # montage/montage_NNN.png, 10x10 GC tiles
    python -m gcseg_headless results [RUN] [--raw DATA]               # results.txt/.json + runs/summary.csv
    python -m gcseg_headless deliver [RUN ...] [--raw DATA]           # runs/delivery/<sample>.zip (all of the above)
    python -m gcseg_headless all DATA [DATA ...]   # segment + objects + ortho + results + montage + fiji + render + zip
    python -m gcseg_headless to-zarr --input X.tif|<slice folder> [--output X.ome.zarr]
    python -m gcseg_headless qc RUNS_ROOT [--reference OTHER/summary.csv]    # qc.html for a whole project
    python -m gcseg_headless sweep projects/<project>.yaml --only ID ... --grid seed=4,5 --grid min_vol_um3=1e5,3e5
    python -m gcseg_headless batch projects/<project>.yaml [--only ID ...] [--until convert|segment|qa] [--publish]

RUN defaults to the newest folder in runs/; DATA defaults to the run's own source (headless runs). arivis runs do
not know their document path: pass --raw (TIFF or OME-Zarr of the same sample). Outputs go into the run folder.
"""
import argparse
import json
import os
import sys

from gcseg import runs


def log(msg):
    print(msg, flush=True)


def _run_and_raw(a):
    run = a.run or runs.latest_run()
    with open(os.path.join(run, "run.json")) as f:
        meta = json.load(f)
    raw = a.raw or meta.get("source")
    if not raw:
        raise SystemExit("%s has no source (arivis run?): pass --raw data/<sample>.tif or .ome.zarr" % run)
    title = meta.get("sample") or os.path.basename(raw.rstrip("/\\")).split(".")[0]
    return run, raw, title


def cmd_segment(a):
    from .segment import segment
    for d in a.data:
        segment(d, a.level, a.bin, log=log)


def cmd_ortho(a):
    from gcseg.render import ortho
    run, raw, title = _run_and_raw(a)
    ortho.render(run, raw, title=title, log=log)


def cmd_slices(a):
    from gcseg.render import slices
    run, raw, title = _run_and_raw(a)
    slices.render(run, raw, n=a.n, title=title, log=log)


def cmd_objects(a):
    from gcseg.render import objects
    objects.render(a.run or runs.latest_run(), log=log)


def cmd_fiji(a):
    from gcseg.render import fiji
    run, raw, _title = _run_and_raw(a)
    fiji.render(run, raw, max_mb=a.max_mb, log=log)


def cmd_results(a):
    from gcseg.render import results
    run, raw, _title = _run_and_raw(a)
    results.render(run, raw, log=log)


def cmd_deliver(a):
    from gcseg.deliver import deliver
    for run in (a.runs or [runs.latest_run()]):
        deliver(run, a.raw, log=log)


def cmd_montage(a):
    from gcseg.render import montage
    run, raw, _title = _run_and_raw(a)
    montage.render(run, raw, box_um=a.box_um, log=log)


def _render_kw(a):
    w, h = (int(v) for v in a.size.lower().split("x"))
    return dict(modes=[m.strip() for m in a.modes.split(",") if m.strip()], n_frames=a.frames, size=(w, h), fps=a.fps)


def cmd_render(a):
    from gcseg.render import volume
    run, raw, title = _run_and_raw(a)
    volume.render(run, raw, title=title, log=log, **_render_kw(a))


def cmd_all(a):
    from gcseg.render import fiji, montage, objects, ortho, results, slices, volume
    from .segment import segment, sample_name
    for d in a.data:
        run = segment(d, a.level, a.bin, log=log)
        objects.render(run, log=log)                    # first: ortho + montage colour flagged objects from it
        ortho.render(run, d, title=sample_name(d), log=log)
        slices.render(run, d, title=sample_name(d), log=log)
        results.render(run, d, log=log)
        montage.render(run, d, box_um=a.box_um, log=log)
        fiji.render(run, d, max_mb=a.max_mb, log=log)
        volume.render(run, d, title=sample_name(d), log=log, **_render_kw(a))
        from gcseg.deliver import deliver
        deliver(run, d, log=log)


def cmd_qc(a):
    from gcseg.render import qc
    root, ref = a.root, a.reference
    if root.endswith((".yaml", ".yml")):                      # a project manifest: its runs_root + qc_reference
        from .batch import _abs, load_manifest
        m = load_manifest(root)
        root = m["runs_root"]
        ref = ref or [_abs(p) for p in (m.get("qc_reference") or []) if os.path.exists(_abs(p))]
    qc.render(root, reference=ref, log=log)


def cmd_sweep(a):
    from .sweep import parse_grid, run_sweep
    return run_sweep(a.manifest, parse_grid(a.grid), only=a.only, out_root=a.out, log=log)


def cmd_batch(a):
    from .batch import run_batch
    opts = dict(level=a.level, bin=a.bin, box_um=a.box_um, max_mb=a.max_mb, render_kw=_render_kw(a))
    return run_batch(a.manifest, only=a.only, until=a.until, force=a.force, do_publish=a.publish, opts=opts, log=log)


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if argv[:1] == ["to-zarr"]:                       # own argparse (also used by tools/tiff_to_zarr.py)
        from .to_zarr import main as to_zarr_main
        to_zarr_main(argv[1:])
        return 0
    ap = argparse.ArgumentParser(prog="gcseg_headless", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    def seg_args(p):
        p.add_argument("data", nargs="+", help=".ome.zarr (or ImageJ ZCYX .tif) per sample")
        p.add_argument("--level", type=int, help="OME-Zarr level to analyse (default 1 = arivis 50%% grid)")
        p.add_argument("--bin", type=int, help="extra binning (default: YAML; TIFF 2)")

    def run_args(p):
        p.add_argument("run", nargs="?", help="run folder (default: newest in runs/)")
        p.add_argument("--raw", help="raw data to render (default: the run's source)")

    def gif_args(p):
        p.add_argument("--modes", default="volume,surfaces", help="comma list of volume, surfaces, surfaces-only")
        p.add_argument("--frames", type=int, default=72, help="frames per full turn")
        p.add_argument("--fps", type=int, default=15)
        p.add_argument("--size", default="600x900", help="frame size WxH (portrait: the rotation axis is vertical)")

    p = sub.add_parser("segment", help="segment samples -> run folders")
    seg_args(p)
    p.set_defaults(fn=cmd_segment)
    p = sub.add_parser("ortho", help="orthogonal MIPs of the GC channel (+ object outlines)")
    run_args(p)
    p.set_defaults(fn=cmd_ortho)
    p = sub.add_parser("slices", help="XY in-plane slices with the outlines cutting each plane (dense data)")
    run_args(p)
    p.add_argument("--n", type=int, default=9, help="number of planes (default 9)")
    p.set_defaults(fn=cmd_slices)
    p = sub.add_parser("objects", help="objects.csv: volume, position and shape flag per object")
    p.add_argument("run", nargs="?", help="run folder (default: newest in runs/)")
    p.set_defaults(fn=cmd_objects)
    p = sub.add_parser("fiji", help="subsampled 3D TIFFs (image + labels) for Fiji")
    run_args(p)
    p.add_argument("--max-mb", type=float, default=1000.0, help="size budget of fiji_image.tif (default 1000 MB)")
    p.set_defaults(fn=cmd_fiji)
    p = sub.add_parser("results", help="results.txt: GC count, volumes, spleen volume and ratios (+ summary.csv)")
    run_args(p)
    p.set_defaults(fn=cmd_results)
    p = sub.add_parser("deliver", help="runs/delivery/<sample>.zip: results, objects, ortho, GIFs, montage, Fiji TIFFs")
    p.add_argument("runs", nargs="*", help="run folders (default: newest in runs/)")
    p.add_argument("--raw", help="raw data, if something must be rendered first (default: the run's source)")
    p.set_defaults(fn=cmd_deliver)
    p = sub.add_parser("montage", help="montage/montage_NNN.png: 10 x 10 tiles, one GC per tile")
    run_args(p)
    p.add_argument("--box-um", type=float, default=400.0, help="tile box size in um (default 400)")
    p.set_defaults(fn=cmd_montage)
    p = sub.add_parser("render", help="rotating volume / surface GIFs")
    run_args(p)
    gif_args(p)
    p.set_defaults(fn=cmd_render)
    p = sub.add_parser("all", help="segment + objects + ortho + results + montage + fiji + render + delivery zip per sample")
    seg_args(p)
    gif_args(p)
    p.add_argument("--max-mb", type=float, default=1000.0, help="size budget of fiji_image.tif (default 1000 MB)")
    p.add_argument("--box-um", type=float, default=400.0, help="montage tile box size in um (default 400)")
    p.set_defaults(fn=cmd_all)
    p = sub.add_parser("qc", help="qc.html: one QC page for all run folders under a runs root (project)")
    p.add_argument("root", help="runs root (e.g. /mnt/Data/kko/gcseg/runs/MT26_flu) or a project manifest .yaml")
    p.add_argument("--reference", nargs="*", help="summary.csv of earlier batches: highlight values outside their range")
    p.set_defaults(fn=cmd_qc)
    sub.add_parser("to-zarr", help="convert an ImageJ .tif or a per-(C,Z) OME-TIFF slice folder to OME-Zarr")
    p = sub.add_parser("sweep", help="compare parameter settings on a few samples (asked-for comparisons only)")
    p.add_argument("manifest", help="projects/<project>.yaml (samples must be converted)")
    p.add_argument("--grid", action="append", required=True, help="name=v1,v2,... (repeat for a grid)")
    p.add_argument("--only", nargs="+", help="sample ids")
    p.add_argument("--out", help="default: <runs_root>_sweep")
    p.set_defaults(fn=cmd_sweep)
    p = sub.add_parser("batch", help="routine batch from a project manifest (convert, segment, QA, deliver; resumable)")
    p.add_argument("manifest", help="projects/<project>.yaml")
    p.add_argument("--only", nargs="+", help="sample ids (e.g. one sample for QA first)")
    p.add_argument("--until", choices=("convert", "segment", "qa", "deliver"), default="deliver",
                   help="stop after this step (qa = objects + ortho + results + montage + GIFs)")
    p.add_argument("--force", action="store_true", help="re-run samples that already have a delivery zip")
    p.add_argument("--publish", action="store_true", help="copy delivery zips + summary.csv to the manifest's deliver_to")
    p.add_argument("--level", type=int, help="OME-Zarr level to analyse (default 1)")
    p.add_argument("--bin", type=int, help="extra binning (default: YAML)")
    p.add_argument("--max-mb", type=float, default=1000.0, help="size budget of fiji_image.tif (default 1000 MB)")
    p.add_argument("--box-um", type=float, default=400.0, help="montage tile box size in um (default 400)")
    gif_args(p)
    p.set_defaults(fn=cmd_batch)
    a = ap.parse_args(argv)
    return a.fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
