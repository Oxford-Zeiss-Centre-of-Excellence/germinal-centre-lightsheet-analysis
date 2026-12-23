"""qc.html: one self-contained QC page per runs root (project), for checking a batch before delivery.

    python -m gcseg_headless qc runs/my_project [--reference runs/earlier_project/summary.csv]

Top: one row per sample (count, GC-sized count, GC / spleen %, spleen volume, flagged), values outside the reference
batch's range highlighted; group means. Below: per sample the ortho outline + raw projections, the first montage
page and a GC-size histogram. Reads only run folders (results.json, objects.csv, PNGs); images are linked relatively,
so copy the page together with <sample>/ortho_*.png and <sample>/montage/montage_001.png.
"""
import csv
import datetime
import glob
import html
import json
import math
import os

GC_SIZED_UM3 = 1e6            # ~124 um equivalent diameter: "GC-sized" vs small fragments (a typical median GC is ~2e6 um3)
COLUMNS = [                   # key, label, format, compared to the reference range
    ("n_gc", "GCs", "%d", True),
    ("n_gc_sized", "GC-sized (>=1e6 um3)", "%d", True),
    ("gc_volume_fraction_pct", "GC / spleen %", "%.2f", True),
    ("spleen_volume_mm3", "spleen mm3", "%.1f", True),
    ("gc_volume_total_mm3", "GC total mm3", "%.3f", True),
    ("gc_eq_diameter_median_um", "median diam um", "%.0f", True),
    ("n_flagged", "flagged", "%d", False),
]
KEY_PARAMS = ("seed", "grow", "grow_core", "min_vol_um3", "contrast_sigma_um")    # shown per sample; all in run.json
FILES = ("ortho_labels.png", "slices_xy.png", "ortho_green.png", os.path.join("montage", "montage_001.png"))

CSS = """
:root{--bg:#fff;--fg:#1d1d1f;--mut:#6e6e73;--line:#d2d2d7;--card:#f5f5f7;--hi:#fff1d6;--hiFg:#8a4b00;--lo:#e3f0ff;
--loFg:#0b4f9c;--bar:#4f7cff;--bar2:#b0b0b8}
@media (prefers-color-scheme:dark){:root{--bg:#111113;--fg:#ececf0;--mut:#9a9aa2;--line:#2c2c31;--card:#1b1b1f;
--hi:#3a2a10;--hiFg:#ffc46b;--lo:#10253f;--loFg:#8cc0ff;--bar:#7d9cff;--bar2:#55555d}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.45 system-ui,sans-serif}
main{max-width:1400px;margin:0 auto;padding:24px 16px 64px}h1{font-size:22px;margin:0 0 4px}
h2{font-size:17px;margin:36px 0 8px}.mut{color:var(--mut)}table{border-collapse:collapse;width:100%;margin:12px 0}
th,td{padding:6px 8px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}
th:first-child,td:first-child,th:nth-child(2),td:nth-child(2){text-align:left}th{font-weight:600;color:var(--mut)}
.hi{background:var(--hi);color:var(--hiFg);font-weight:600}.lo{background:var(--lo);color:var(--loFg);font-weight:600}
.wrap{overflow-x:auto}a{color:inherit}.imgs{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px}
.imgs a{display:block;background:var(--card);border-radius:8px;padding:6px}.imgs img{width:100%;display:block}
.imgs span{font-size:12px;color:var(--mut)}.card{background:var(--card);border-radius:10px;padding:12px 14px}
.legend span{display:inline-block;padding:1px 6px;border-radius:4px;margin-right:8px}
svg text{fill:var(--mut);font-size:10px}
"""


def _load(run_dir):
    with open(os.path.join(run_dir, "results.json")) as f:
        r = json.load(f)
    vols = []
    p = os.path.join(run_dir, "objects.csv")
    if os.path.exists(p):
        with open(p) as f:
            vols = [float(o["volume_um3"]) for o in csv.DictReader(f)]
    r["n_gc_sized"] = sum(1 for v in vols if v >= GC_SIZED_UM3)
    r["_vols"] = vols
    r["_dir"] = os.path.basename(run_dir)
    return r


def _reference(paths):
    """{key: (min, max)} over the rows of reference summary.csv files (n_gc_sized needs objects.csv beside them)."""
    rows = []
    for p in paths or []:
        root = os.path.dirname(os.path.abspath(p))
        with open(p) as f:
            for r in csv.DictReader(f):
                run = os.path.join(root, r.get("run") or r["sample"])
                if os.path.exists(os.path.join(run, "results.json")):
                    rows.append(_load(run))
                else:
                    rows.append({k: float(v) for k, v in r.items() if _num(v)})
    rng = {}
    for k, _l, _f, cmp_ in COLUMNS:
        vals = [float(r[k]) for r in rows if cmp_ and r.get(k) not in (None, "")]
        if vals:
            rng[k] = (min(vals), max(vals))
    return rng, len(rows)


def _num(v):
    try:
        float(v)
        return True
    except (TypeError, ValueError):
        return False


def _hist_svg(vols, w=300, h=90):
    """Histogram of log10(GC volume um3), 4.5..7.5; the dashed line marks GC-sized (1e6 um3)."""
    lo, hi, nb = 4.5, 7.5, 30
    counts = [0] * nb
    for v in vols:
        if v > 0:
            i = int((math.log10(v) - lo) / (hi - lo) * nb)
            counts[min(max(i, 0), nb - 1)] += 1
    top = max(counts) or 1
    bw = w / float(nb)
    x6 = (6 - lo) / (hi - lo) * w
    bars = "".join('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="var(%s)"/>'
                   % (i * bw + 0.5, h - 14 - c / float(top) * (h - 20), bw - 1, c / float(top) * (h - 20),
                      "--bar" if lo + (i + 0.5) * (hi - lo) / nb >= 6 else "--bar2") for i, c in enumerate(counts))
    ticks = "".join('<text x="%.0f" y="%d" text-anchor="middle">1e%d</text>' % ((e - lo) / (hi - lo) * w, h - 2, e)
                    for e in (5, 6, 7))
    return ('<svg viewBox="0 0 %d %d" width="100%%" role="img" aria-label="GC volume histogram">%s'
            '<line x1="%.1f" x2="%.1f" y1="0" y2="%d" stroke="var(--fg)" stroke-dasharray="3 3" stroke-width="1"/>%s'
            '</svg>' % (w, h, bars, x6, x6, h - 14, ticks))


def render(root, reference=None, out=None, log=None):
    """Write <root>/qc.html for every run folder under `root` that has results.json; returns its path."""
    runs = [_load(os.path.dirname(p)) for p in sorted(glob.glob(os.path.join(root, "*", "results.json")))]
    rng, nref = _reference(reference)
    esc = html.escape
    project = next((r.get("project") for r in runs if r.get("project")), os.path.basename(os.path.abspath(root)))
    status = {}
    sp = os.path.join(root, "batch_status.csv")
    if os.path.exists(sp):
        with open(sp) as f:
            status = {r["id"]: r for r in csv.DictReader(f)}

    def cell(r, k, fmt, cmp_):
        v = r.get(k)
        if v in (None, ""):
            return "<td>-</td>"
        cls = ""
        if cmp_ and k in rng:
            lo, hi = rng[k]
            cls = ' class="hi"' if v > hi * 1.0001 else (' class="lo"' if v < lo * 0.9999 else "")
        return "<td%s>%s</td>" % (cls, fmt % v)

    head = "".join("<th>%s</th>" % esc(l) for _k, l, _f, _c in COLUMNS)
    body = "".join('<tr><td><a href="#%s">%s</a></td><td>%s</td>%s</tr>'
                   % (esc(r["_dir"]), esc(r["sample"]), esc(r.get("group") or ""),
                      "".join(cell(r, k, f, c) for k, _l, f, c in COLUMNS)) for r in runs)
    if rng:
        body += '<tr class="mut"><td>reference</td><td>n=%d</td>%s</tr>' % (nref, "".join(
            "<td>%s</td>" % (("%s - %s" % (f % rng[k][0], f % rng[k][1])) if k in rng else "")
            for k, _l, f, _c in COLUMNS))
    groups = sorted(set(r.get("group") for r in runs if r.get("group")))
    gtab = ""
    if groups:
        rows = []
        for g in groups:
            rs = [r for r in runs if r.get("group") == g]
            rows.append("<tr><td>%s</td><td>n=%d</td>%s</tr>" % (esc(g), len(rs), "".join(
                "<td>%s</td>" % (f % (sum(float(r.get(k) or 0) for r in rs) / len(rs)) if "d" not in f else
                                 "%.0f" % (sum(float(r.get(k) or 0) for r in rs) / len(rs)))
                for k, _l, f, _c in COLUMNS)))
        gtab = ('<h2>Group means</h2><div class="wrap"><table><tr><th>group</th><th></th>%s</tr>%s</table></div>'
                % (head, "".join(rows)))
    missing = [i for i, s in sorted(status.items()) if s.get("status") not in ("ok", "qa", "skipped (done)")
               and not os.path.exists(os.path.join(root, i, "results.json"))]
    secs = []
    for r in runs:
        d = r["_dir"]
        imgs = "".join('<a href="%s/%s"><img loading="lazy" src="%s/%s" alt="%s %s"><span>%s</span></a>'
                       % (esc(d), esc(p.replace(os.sep, "/")), esc(d), esc(p.replace(os.sep, "/")), esc(d), esc(p),
                          esc(p)) for p in FILES if os.path.exists(os.path.join(root, d, p)))
        st = status.get(r["sample"], {})
        secs.append(
            '<h2 id="%s">%s <span class="mut">%s</span></h2><div class="imgs">%s<div class="card">'
            "<b>%d GCs</b>, %d GC-sized, %.2f %% of a %.1f mm3 spleen; %d flagged<br>"
            '<span class="mut">GC volume histogram (um3, log); blue = GC-sized</span>%s'
            '<span class="mut">%s<br>segmented %s %s &middot; <a href="%s/run.json">run.json</a></span></div></div>'
            % (esc(d), esc(r["sample"]), esc(r.get("group") or ""), imgs, r.get("n_gc", 0), r["n_gc_sized"],
               r.get("gc_volume_fraction_pct", 0), r.get("spleen_volume_mm3", 0), r.get("n_flagged", 0),
               _hist_svg(r["_vols"]), esc(", ".join("%s %g" % (k, v) for k, v in (r.get("method_params") or {}).items() if k in KEY_PARAMS)),
               esc(str(r.get("segmented", ""))), esc(st.get("status", "")), esc(d)))
    page = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>QC %s</title><style>%s</style></head>
<body><main><h1>QC %s</h1><div class="mut">%d samples &middot; written %s &middot; %s</div>
<p class="legend"><span class="hi">above</span><span class="lo">below</span> the reference range%s</p>
<div class="wrap"><table><tr><th>sample</th><th>group</th>%s</tr>%s</table></div>%s%s%s</main></body></html>
""" % (esc(project), CSS, esc(project), len(runs), datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
       esc(os.path.abspath(root)),
       (" (%d reference samples)" % nref) if rng else " (no reference given)", head, body, gtab,
       ('<p class="mut">not segmented yet: %s</p>' % esc(", ".join(missing))) if missing else "", "".join(secs))
    out = out or os.path.join(root, "qc.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(page)
    if log:
        log("wrote %s (%d samples)" % (out, len(runs)))
    return out
