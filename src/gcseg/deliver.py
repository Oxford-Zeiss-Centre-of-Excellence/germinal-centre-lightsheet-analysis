"""Delivery zip per run folder: everything a collaborator needs, in one file.

    <runs>/delivery/<sample>.zip
        <sample>/README.txt            what each file is
        <sample>/results.txt, results.json, objects.csv
        <sample>/ortho_green.png, ortho_labels.png, volume.gif, surfaces.gif
        <sample>/montage/montage_NNN.png
        <sample>/fiji_image.tif, fiji_labels.tif, fiji_roi.zip
        all_samples_summary.csv        one row per sample (<runs>/summary.csv)

Missing parts are rendered first (objects, results, ortho, montage, fiji; they need the raw data, by default the run's
own source). The GIFs need pyvista (headless env); if they are missing and cannot be made, the zip is written without
them and a warning is logged.
"""
import glob
import json
import os
import zipfile

README = """{sample} - germinal-centre segmentation ({method})
Segmented {time}. Raw data: {source}

results.txt / results.json   number of GCs, GC volumes (total, median, IQR, range), spleen volume,
                             total GC volume / spleen volume, GCs per mm3 of spleen
objects.csv                  one row per GC: id, volume_um3, equivalent diameter, centroid and bounding box (um),
                             compactness, elongation, flag (ok / non-compact / elongated)
ortho_green.png              XY / XZ / YZ maximum projections of the GC channel
ortho_labels.png             the same with one outline per GC (cyan ok, orange flagged)
montage/montage_NNN.png      10 x 10 tiles, one GC per 400 um tile (largest first), GC-channel projection over that
                             GC's depth, its outline and caption (id, volume, flag); ids match objects.csv
volume.gif, surfaces.gif     rotating 3D views of the GC channel and of the segmented GCs
fiji_image.tif               down-sampled 3D image for Fiji (channels: GC, reference; voxel {vz:.1f} x {vy:.1f} x {vx:.1f} um)
fiji_labels.tif              the GC labels on the same grid (each GC its own value = its id in objects.csv)
                             In Fiji: open both, Image > Color > Merge Channels or use the labels as an overlay;
                             the voxel size is set, so measurements are in um. Report volumes from objects.csv /
                             results.txt (full analysis grid), not from the down-sampled labels.
fiji_roi.zip                 ROI Manager outlines on fiji_image.tif: one ROI per GC per z-slice, named
                             GC<id>-z<slice> (id as in objects.csv; a 2nd/3rd piece of the same GC on a slice gets
                             b, c, ...; cyan ok, orange flagged). Open fiji_image.tif,
                             then drag fiji_roi.zip onto Fiji (or ROI Manager > More > Open); tick "Show All".
../all_samples_summary.csv   the results of every sample delivered from the same run directory, one row each
"""


def _ensure(run_dir, raw, log):
    from .render import fiji, montage, objects, ortho, results
    have = lambda *names: all(os.path.exists(os.path.join(run_dir, n)) for n in names)
    if not have("objects.csv"):
        objects.render(run_dir, log=log)
    if not have("results.txt", "results.json"):
        results.render(run_dir, raw, log=log)
    if not have("ortho_green.png", "ortho_labels.png"):
        ortho.render(run_dir, raw, log=log)
    if not glob.glob(os.path.join(run_dir, "montage", "montage_*.png")):
        montage.render(run_dir, raw, log=log)
    if not have("fiji_image.tif", "fiji_labels.tif", "fiji_roi.zip"):
        fiji.render(run_dir, raw, log=log)
    if not have("volume.gif", "surfaces.gif"):
        try:
            from .render import volume
            volume.render(run_dir, raw, log=log)
        except Exception as e:                       # noqa: BLE001 - pyvista missing (py3.8 env) etc.
            if log:
                log("WARNING no GIFs for %s (%s); the zip is written without them" % (run_dir, e))


def deliver(run_dir, raw=None, out_dir=None, log=None):
    """Write <runs>/delivery/<sample>.zip for one run folder; returns its path."""
    import tifffile
    with open(os.path.join(run_dir, "run.json")) as f:
        meta = json.load(f)
    raw = raw or meta.get("source")
    if not raw:
        raise SystemExit("%s has no source (arivis run?): pass --raw data/<sample>.tif or .ome.zarr" % run_dir)
    _ensure(run_dir, raw, log)
    sample = meta.get("sample") or os.path.basename(os.path.abspath(run_dir))
    root = os.path.dirname(os.path.abspath(run_dir))
    out_dir = out_dir or os.path.join(root, "delivery")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "%s.zip" % sample)
    with tifffile.TiffFile(os.path.join(run_dir, "fiji_image.tif")) as tf:
        ij = tf.imagej_metadata or {}
        xres = tf.pages[0].tags["XResolution"].value
    vxy = xres[1] / float(xres[0])
    files = ["results.txt", "results.json", "objects.csv", "ortho_green.png", "ortho_labels.png", "volume.gif",
             "surfaces.gif", "fiji_image.tif", "fiji_labels.tif", "fiji_roi.zip"]
    files = [f for f in files if os.path.exists(os.path.join(run_dir, f))]
    files += sorted(os.path.relpath(p, run_dir) for p in glob.glob(os.path.join(run_dir, "montage", "montage_*.png")))
    tmp = path + ".part"
    with zipfile.ZipFile(tmp, "w", allowZip64=True) as z:
        z.writestr("%s/README.txt" % sample, README.format(
            sample=sample, method=meta.get("method", ""), time=meta.get("time", "?"), source=meta.get("source", "?"),
            vz=float(ij.get("spacing", 0.0)), vy=vxy, vx=vxy), compress_type=zipfile.ZIP_DEFLATED)
        for f in files:
            stored = f.lower().endswith((".png", ".gif"))
            z.write(os.path.join(run_dir, f), "%s/%s" % (sample, f.replace(os.sep, "/")),
                    compress_type=zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED)
        summary = os.path.join(root, "summary.csv")
        if os.path.exists(summary):
            z.write(summary, "all_samples_summary.csv", compress_type=zipfile.ZIP_DEFLATED)
    os.replace(tmp, path)
    if log:
        log("wrote %s (%d files, %.0f MB)" % (path, len(files) + 1, os.path.getsize(path) / 1e6))
    return path
