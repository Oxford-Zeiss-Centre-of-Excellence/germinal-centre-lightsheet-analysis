"""Routine batch: one project manifest -> OME-Zarr -> segmentation + QA + delivery zips -> collaborator folder.

    python -m gcseg_headless batch projects/my_project.yaml                  # every sample, resumable
    python -m gcseg_headless batch projects/my_project.yaml --only sample1   # QA one sample first
    python -m gcseg_headless batch projects/my_project.yaml --until convert  # just the (I/O-bound) conversions
    python -m gcseg_headless batch projects/my_project.yaml --publish        # copy zips + summary to deliver_to

Manifest (YAML; relative paths are relative to the repo root):
    project: my_project
    source_root: /path/to/raw          # each sample's `source` is relative to it
    data_root: data/my_project         # <id>/<id>.ome.zarr + <id>.gcseg.yaml are written here
    runs_root: runs/my_project         # run folders, summary.csv, delivery/
    deliver_to: /path/to/share         # --publish copies the deliveries + summary.csv here
    publish_as: folders                # folders = one unpacked folder per sample; zip (default) = the zips
    qc_reference: [runs/earlier_project/summary.csv]   # optional: qc.html highlights values outside these batches' range
    channels: {gc: 2, ref: 1}          # 1-based, written into new sample YAMLs
    params: {seed: 4.0}                # method parameters for new sample YAMLs
    samples:
      - {id: sample1, group: control, source: <folder or .tif>, calibration_um: [2.0, 4.794, 4.794]}  # optional

Resuming: a finished OME-Zarr is never re-converted; a sample whose run folder already has its delivery zip is
skipped unless --force. An existing sample YAML is never overwritten (tuned parameters win over the manifest).
Per-sample status (ok / failed + error) goes to <runs_root>/batch_status.csv; one failure does not stop the batch.
"""
import csv
import datetime
import os
import shutil
import time
import traceback

import yaml

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
STEPS = ("convert", "segment", "qa", "deliver")


def _abs(p):
    return p if os.path.isabs(p) else os.path.join(REPO, p)


def load_manifest(path):
    with open(path, encoding="utf-8") as f:
        m = yaml.safe_load(f)
    for k in ("project", "source_root", "data_root", "runs_root", "samples"):
        if k not in m:
            raise SystemExit("%s: missing '%s'" % (path, k))
    ids = [s["id"] for s in m["samples"]]
    dup = sorted(set(i for i in ids if ids.count(i) > 1))
    if dup:
        raise SystemExit("%s: duplicate sample ids %s" % (path, dup))
    for k in ("source_root", "data_root", "runs_root", "deliver_to"):
        if m.get(k):
            m[k] = _abs(m[k])
    return m


def zarr_path(m, s):
    return os.path.join(m["data_root"], s["id"], s["id"] + ".ome.zarr")


def ensure_config(m, s, zarr, shape_zcyx, voxel_um, log):
    """Create <id>.gcseg.yaml from the manifest if missing; returns its path."""
    from gcseg_studio.config import SampleConfig
    cfg = SampleConfig.for_data(zarr)
    if os.path.exists(cfg.path):
        cal = s.get("calibration_um")                     # the manifest's calibration is a fact, not a tuning
        if cal and [float(v) for v in cal] != [float(v) for v in (cfg.data.get("calibration_um") or [])]:
            cfg.set_data(calibration_um=cal)
            cfg.save(event="calibration", source="batch", calibration_um=[float(v) for v in cal])
            log("%s: calibration in %s set to %s um" % (s["id"], cfg.path, cal))
        return cfg.path
    cfg.set(params=m.get("params") or {}, framework=m.get("framework") or {}, channels=m.get("channels") or {})
    cfg.set_data(shape_zcyx=shape_zcyx, calibration_um=s.get("calibration_um") or voxel_um)
    cfg.save(event="create", source="batch", project=m["project"], group=s.get("group"))
    log("%s: wrote %s" % (s["id"], cfg.path))
    return cfg.path


def zarr_info(zarr):
    import zarr as zr
    g = zr.open_group(zarr, mode="r")
    shape = g["0"].shape                                                  # (t, c, z, y, x)
    scale = g.attrs["ome"]["multiscales"][0]["datasets"][0]["coordinateTransformations"][0]["scale"]
    return (shape[2], shape[1], shape[3], shape[4]), tuple(float(v) for v in scale[2:])


def process(m, s, until, force, opts, log):
    from gcseg.deliver import deliver
    from gcseg.render import fiji, montage, objects, ortho, results, slices, volume
    from .segment import segment
    from .to_zarr import convert, set_voxel

    sid = s["id"]
    zarr = zarr_path(m, s)
    if not os.path.exists(zarr):
        src = os.path.join(m["source_root"], s["source"])
        convert(src, zarr, name=sid, log=log, voxel_um=s.get("calibration_um"))
    else:
        log("%s: %s exists, not re-converting" % (sid, zarr))
        if s.get("calibration_um"):
            set_voxel(zarr, s["calibration_um"], log=log)
    shape, vox = zarr_info(zarr)
    ensure_config(m, s, zarr, shape, vox, log)
    if until == "convert":
        return "converted"

    run = os.path.join(m["runs_root"], sid)
    zipf = os.path.join(m["runs_root"], "delivery", sid + ".zip")
    if os.path.exists(zipf) and not force:
        log("%s: %s exists -> skipped (use --force to redo)" % (sid, zipf))
        return "skipped (done)"
    extra = {"project": m["project"], "group": s.get("group")}
    run = segment(zarr, opts.get("level"), opts.get("bin"), root=m["runs_root"], log=log, extra_meta=extra)
    if until == "segment":
        return "segmented"
    objects.render(run, log=log)
    ortho.render(run, zarr, title=sid, log=log)
    slices.render(run, zarr, title=sid, log=log)
    results.render(run, zarr, log=log)
    montage.render(run, zarr, box_um=opts.get("box_um", 400.0), log=log)
    volume.render(run, zarr, title=sid, log=log, **opts.get("render_kw", {}))      # rotating GIFs: part of QA
    if until == "qa":
        return "qa"
    fiji.render(run, zarr, max_mb=opts.get("max_mb", 1000.0), log=log)
    deliver(run, zarr, log=log)
    return "ok"


def _status(m, rows):
    path = os.path.join(m["runs_root"], "batch_status.csv")
    old = {}
    if os.path.exists(path):
        with open(path) as f:
            old = {r["id"]: r for r in csv.DictReader(f)}
    old.update({r["id"]: r for r in rows})
    os.makedirs(m["runs_root"], exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, ["id", "group", "status", "seconds", "time", "error"], lineterminator="\n")
        w.writeheader()
        for k in sorted(old):
            w.writerow(old[k])
    return path


def _publish_folder(zipf, dest, log):
    """Unpack one delivery zip into dest/<sample>/ (same content as the zip), atomically: written to .<sample>.part,
    then swapped in. A marker records the zip it came from, so an unchanged sample is not copied again."""
    import json
    import zipfile
    sid = os.path.splitext(os.path.basename(zipf))[0]
    target, part, old = (os.path.join(dest, n) for n in (sid, "." + sid + ".part", "." + sid + ".old"))
    stamp = {"zip": os.path.basename(zipf), "size": os.path.getsize(zipf), "mtime": int(os.path.getmtime(zipf))}
    marker = os.path.join(target, ".gcseg_published.json")
    if os.path.exists(marker):
        with open(marker) as f:
            if json.load(f) == stamp:
                return False
    for d in (part, old):
        if os.path.exists(d):
            shutil.rmtree(d)
    os.makedirs(part)
    with zipfile.ZipFile(zipf) as z:
        for info in z.infolist():
            name = info.filename
            if name.endswith("/") or not name.startswith(sid + "/"):
                continue                                            # all_samples_summary.csv: once, at the top
            out = os.path.join(part, *name[len(sid) + 1:].split("/"))
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with z.open(info) as src, open(out, "wb") as dst:
                shutil.copyfileobj(src, dst, 16 << 20)
    with open(os.path.join(part, ".gcseg_published.json"), "w") as f:
        json.dump(stamp, f)
    if os.path.exists(target):
        os.rename(target, old)
    os.rename(part, target)
    if os.path.exists(old):
        shutil.rmtree(old)
    log("published %s/ -> %s" % (sid, dest))
    return True


def publish(m, log):
    """Copy the deliveries + summary.csv to the manifest's deliver_to (the collaborator's folder).
    publish_as: zip (default) = the delivery zips; folders = each zip unpacked into <deliver_to>/<sample>/."""
    dest = m.get("deliver_to")
    if not dest:
        raise SystemExit("manifest has no deliver_to")
    mode = m.get("publish_as", "zip")
    if mode not in ("zip", "folders"):
        raise SystemExit("publish_as must be zip or folders, not %r" % mode)
    os.makedirs(dest, exist_ok=True)
    src_dir = os.path.join(m["runs_root"], "delivery")
    zips = [os.path.join(src_dir, f) for f in sorted(os.listdir(src_dir)) if f.endswith(".zip")]
    files = [os.path.join(m["runs_root"], "summary.csv")] + (zips if mode == "zip" else [])
    for f in files:
        t = os.path.join(dest, os.path.basename(f))
        if os.path.exists(t) and os.path.getsize(t) == os.path.getsize(f) and os.path.getmtime(t) >= os.path.getmtime(f):
            continue
        log("copy %s -> %s" % (os.path.basename(f), dest))
        shutil.copy2(f, t + ".part")
        os.replace(t + ".part", t)
    n = sum(_publish_folder(z, dest, log) for z in zips) if mode == "folders" else 0
    log("published to %s as %s: %d samples%s" % (dest, mode, len(zips), (" (%d updated)" % n) if mode == "folders" else ""))


def run_batch(manifest, only=None, until="deliver", force=False, do_publish=False, opts=None, log=print):
    from gcseg.render.results import write_summary
    m = load_manifest(manifest)
    samples = [s for s in m["samples"] if not only or s["id"] in only]
    missing = sorted(set(only or []) - set(s["id"] for s in samples))
    if missing:
        raise SystemExit("not in manifest: %s" % missing)
    log("== %s: %d sample(s), until %s -> %s" % (m["project"], len(samples), until, m["runs_root"]))
    rows = []
    for i, s in enumerate(samples):
        log("== [%d/%d] %s (%s)" % (i + 1, len(samples), s["id"], s.get("group", "")))
        t0 = time.time()
        row = {"id": s["id"], "group": s.get("group", ""), "error": "",
               "time": datetime.datetime.now().isoformat(timespec="seconds")}
        try:
            row["status"] = process(m, s, until, force, opts or {}, log)
        except Exception as e:                                      # keep going; the status file says what failed
            row["status"], row["error"] = "failed", "%s: %s" % (type(e).__name__, e)
            log(traceback.format_exc())
        row["seconds"] = round(time.time() - t0)
        rows.append(row)
        _status(m, rows)
    if os.path.isdir(m["runs_root"]):
        write_summary(m["runs_root"])
        if until != "convert":
            from gcseg.render import qc
            refs = [_abs(p) for p in (m.get("qc_reference") or []) if os.path.exists(_abs(p))]
            qc.render(m["runs_root"], reference=refs, log=log)
    bad = [r["id"] for r in rows if r["status"] == "failed"]
    log("== %s done: %d ok, %d failed %s | status %s"
        % (m["project"], len(rows) - len(bad), len(bad), bad or "", os.path.join(m["runs_root"], "batch_status.csv")))
    if do_publish:
        if bad:
            log("not publishing: failed samples %s" % bad)
        else:
            publish(m, log)
    return 1 if bad else 0
