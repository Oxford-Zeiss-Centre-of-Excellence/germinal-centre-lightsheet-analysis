"""Headless pipeline: segment from OME-Zarr, then QA renderings, all without a GUI.

    python -m gcseg_headless segment data/M434F/M434F.ome.zarr [--level 1] [--bin N]
    python -m gcseg_headless ortho  [RUN] [--raw DATA]               # ortho_green.png, ortho_labels.png
    python -m gcseg_headless render [RUN] [--raw DATA] [--modes volume,surfaces] [--frames 72] [--size 600x900]
    python -m gcseg_headless all DATA [DATA ...]                     # segment + ortho + render per sample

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


def _render_kw(a):
    w, h = (int(v) for v in a.size.lower().split("x"))
    return dict(modes=[m.strip() for m in a.modes.split(",") if m.strip()], n_frames=a.frames, size=(w, h), fps=a.fps)


def cmd_render(a):
    from gcseg.render import volume
    run, raw, title = _run_and_raw(a)
    volume.render(run, raw, title=title, log=log, **_render_kw(a))


def cmd_all(a):
    from gcseg.render import ortho, volume
    from .segment import segment, sample_name
    for d in a.data:
        run = segment(d, a.level, a.bin, log=log)
        ortho.render(run, d, title=sample_name(d), log=log)
        volume.render(run, d, title=sample_name(d), log=log, **_render_kw(a))


def main(argv=None):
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
    p = sub.add_parser("render", help="rotating volume / surface GIFs")
    run_args(p)
    gif_args(p)
    p.set_defaults(fn=cmd_render)
    p = sub.add_parser("all", help="segment + ortho + render per sample")
    seg_args(p)
    gif_args(p)
    p.set_defaults(fn=cmd_all)
    a = ap.parse_args(argv)
    a.fn(a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
