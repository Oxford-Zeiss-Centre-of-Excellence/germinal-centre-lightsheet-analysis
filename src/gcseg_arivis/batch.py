"""Run the shipped .zpipeline on one or more arivis documents through a RUNNING arivis Pro, then render
orthogonal projections of the exported label images as a sanity check.

    pixi run arivis-batch data/T1014F/T1014F.sis data/M434F/M434F.sis
    pixi run arivis-batch --ortho-only data/T1014F/T1014F.sis          # re-render from existing labels

Per document:
  1. use it if already open in arivis, else open it in a new viewer window;
  2. import adapters/arivis/pipelines/<method>.zpipeline (extracted next to the .sis) and activate it;
  3. point "Export Segments to Labeled Images" at  <sample dir>/labels_<method>/<sample>_<method>.tiff;
  4. run_all() (blocks until arivis finishes);
  5. write <sample dir>/<sample>_<method>_ortho.png: GC-channel MIPs (XY, XZ, YZ) with the label projections.
The raw stack for step 5 is <data dir>/<sample>.tif (the source TIFF next to the sample folder).
"""
import argparse
import glob
import os
import sys
import time

import numpy as np

from . import generate

EXPORT_OP = "arivis.analysis.store.ExportLabelImages"


def _find_or_open(path):
    """Return (viewer, document) for `path`: the viewer already showing it, else an empty viewer (reusing one left
    over from an earlier attempt) or a new 2D window. The viewer is made active and its Analysis panel opened -
    arivis only accepts pipeline calls for a document whose window has an analysis UI."""
    import arivis
    want = os.path.basename(path).lower()
    hit = empty = None
    for v in arivis.App.get_viewer_list():
        if "stackviewmodule" not in str(v.get_viewer_type()):        # analysis panel / 4D views: not image viewers
            continue
        try:
            d = v.get_document()
        except Exception:                                # noqa: BLE001
            continue
        if d is None:
            empty = empty or v
        elif d.get_name().lower() == want:
            hit = (v, d)
            break
    if hit is None:
        v = empty or arivis.App.open_window(arivis.App.VIEWER_2D).get_viewer(0, 0)
        hit = (v, v.open_document(os.path.abspath(path)))
    v, d = hit
    try:
        arivis.App.set_active_viewer(v)
    except Exception:                                    # noqa: BLE001 - older builds: activation not needed
        pass
    v.open_analysis()
    return d


def _tiff_voxel(sis):
    """(z, xy) um of the source TIFF next to the sample folder, or None."""
    import tifffile
    sample = os.path.splitext(os.path.basename(sis))[0]
    raw = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(sis))), sample + ".tif")
    if not os.path.exists(raw):
        return None
    with tifffile.TiffFile(raw) as tf:
        ij = tf.imagej_metadata or {}
        xr = tf.pages[0].tags["XResolution"].value
    return float(ij.get("spacing", 1.0)), xr[1] / xr[0]


def _set_checked(op, name, value):
    """arivis silently ignores writes it cannot apply (e.g. a float into a script parameter it stores as text).
    Try the native type, then a string; read back and fail loudly if neither took."""
    for v in (value, repr(float(value)) if isinstance(value, float) else str(value)):
        op.set_property_value(name, v)
        try:
            if abs(float(op.get_property_value(name)) - float(value)) < 1e-6:
                return
        except (TypeError, ValueError):
            if str(op.get_property_value(name)) == str(value):
                return
    raise RuntimeError("arivis did not accept %s = %r (reads back %r)" % (name, value, op.get_property_value(name)))


def _fix_uncalibrated(doc, pipe, sis, log):
    """If the document reports 1 x 1 x 1 um voxels (uncalibrated .sis), fill the script's voxel overrides from the
    source TIFF calibration, scaled by the Input ROI scaling. The document itself is not modified."""
    ps = doc.get_imagesets()[0].get_pixel_size()
    if tuple(round(float(v), 6) for v in ps) != (1.0, 1.0, 1.0):
        return
    tv = _tiff_voxel(sis)
    if tv is None:
        log("  WARNING: document is uncalibrated (1 um voxels) and no source TIFF found - results will be wrong")
        return
    roi = pipe.get_roi()
    sc = float(roi.get_property_value("Scaling") or 1.0)
    inc_z = bool(roi.get_property_value("ScalingIncludeZ"))
    z_um, xy_um = tv[0] / (sc if inc_z else 1.0), tv[1] / sc
    for op in pipe.get_operations():
        names = op.get_property_names()
        if "Advanced_Voxel_XY_override_um" in names:
            for k, val in (("Advanced_Voxel_XY_override_um", xy_um), ("Advanced_Voxel_Z_override_um", z_um)):
                _set_checked(op, k, val)
    log("  WARNING: %s is uncalibrated (1 um voxels); using source TIFF calibration via script overrides: "
        "xy %.4f um, z %.4f um at Input ROI scaling %.2f. Fix the calibration in arivis to remove this." % (
            os.path.basename(sis), xy_um, z_um, sc))


def labels_dir(sis, method):
    return os.path.join(os.path.dirname(os.path.abspath(sis)), "labels_" + method)


def run_document(sis, method, log=print):
    doc = _find_or_open(sis)
    sample = os.path.splitext(os.path.basename(sis))[0]
    out_dir = labels_dir(sis, method)
    os.makedirs(out_dir, exist_ok=True)
    for f in glob.glob(os.path.join(out_dir, "*.tif*")):     # only our own export folder is cleaned
        os.remove(f)
    pipe = doc.import_pipeline(generate.zpipeline_path(method), os.path.dirname(os.path.abspath(sis)), True)
    doc.set_active_pipeline(pipe)
    for op in pipe.get_operations():
        if op.get_descriptor().get_id() == EXPORT_OP:
            op.set_property_value("FilePath", os.path.join(out_dir, "%s_%s.tiff" % (sample, method)))
            log("  export -> %s" % op.get_property_value("FilePath"))
    _fix_uncalibrated(doc, pipe, sis, log)
    log("  %s: pipeline '%s' imported, running ..." % (sample, pipe.get_name()))
    t0 = time.time()
    pipe.run_all()
    log("  %s: done in %.1f min" % (sample, (time.time() - t0) / 60.0))
    return out_dir


def _read(path):
    import tifffile
    return tifffile.imread(path)


def render_ortho(sis, method, z_step=2, log=print):
    """Stream the exported label planes and the raw GC channel; never holds a full volume in memory."""
    import tifffile
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from scipy import ndimage as ndi

    sample = os.path.splitext(os.path.basename(sis))[0]
    files = sorted(glob.glob(os.path.join(labels_dir(sis, method), "*.tif*")))
    if not files:
        raise RuntimeError("no exported label images in %s" % labels_dir(sis, method))
    raw_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(sis))), sample + ".tif")
    raw = tifffile.memmap(raw_path)                          # ZCYX
    with tifffile.TiffFile(raw_path) as tf:
        ij = tf.imagej_metadata or {}
        xr = tf.pages[0].tags["XResolution"].value
    vxy, vz = xr[1] / xr[0], float(ij.get("spacing", 2.0))
    nz = len(files)
    lab0 = _read(files[0])
    ny, nx = lab0.shape[-2:]
    log("  %s: %d label planes of %s (%s); raw %s" % (sample, nz, lab0.shape, lab0.dtype, raw.shape))
    gc_ch = 1
    xy_raw = np.zeros((ny, nx), np.float32); xy_lab = np.zeros((ny, nx), np.uint32)
    zs = list(range(0, nz, z_step))
    xz_raw = np.zeros((len(zs), nx), np.float32); xz_lab = np.zeros((len(zs), nx), np.uint32)
    yz_raw = np.zeros((len(zs), ny), np.float32); yz_lab = np.zeros((len(zs), ny), np.uint32)
    ids = set()
    for i, z in enumerate(zs):
        lab = _read(files[z]).reshape(ny, nx)
        r = np.asarray(raw[z, gc_ch], np.float32)
        if r.shape != lab.shape:                             # labels from a scaled export -> nearest resize
            lab = lab[np.linspace(0, ny - 1, r.shape[0]).astype(int)][:, np.linspace(0, nx - 1, r.shape[1]).astype(int)]
        np.maximum(xy_raw, r, out=xy_raw); np.maximum(xy_lab, lab, out=xy_lab)
        xz_raw[i] = r.max(0); xz_lab[i] = lab.max(0)
        yz_raw[i] = r.max(1); yz_lab[i] = lab.max(1)
        ids.update(np.unique(lab).tolist())
    n_obj = len(ids - {0})

    rng = np.random.RandomState(1)
    lut = rng.uniform(0.25, 1.0, (int(max(xy_lab.max(), xz_lab.max(), yz_lab.max())) + 1, 3))
    lut[0] = 0

    def overlay(rawp, labp):
        lo, hi = np.percentile(rawp, [0.5, 99.8])
        g = np.clip((rawp - lo) / max(hi - lo, 1e-6), 0, 1)
        rgb = np.dstack([g] * 3)
        m = labp > 0
        rgb[m] = 0.45 * rgb[m] + 0.55 * lut[labp[m]]
        edge = m & ~ndi.binary_erosion(m)
        rgb[edge] = (1.0, 1.0, 0.2)
        return np.dstack([g] * 3), rgb

    asp = vz * z_step / vxy
    panels = [("XY  (max over Z)", xy_raw, xy_lab, 1.0), ("XZ  (max over Y)", xz_raw, xz_lab, asp),
              ("YZ  (max over X)", yz_raw.T, yz_lab.T, 1.0 / asp)]
    fig, ax = plt.subplots(2, 3, figsize=(30, 20), gridspec_kw={"width_ratios": [1.0, 1.0, 0.6]})
    for j, (title, rp, lp, a) in enumerate(panels):
        g, rgb = overlay(rp, lp)
        ax[0, j].imshow(g, aspect=a); ax[0, j].set_title("%s GC channel %s" % (sample, title), fontsize=16)
        ax[1, j].imshow(rgb, aspect=a); ax[1, j].set_title("%s  +  %s labels" % (title, method), fontsize=16)
        for r_ in (0, 1):
            ax[r_, j].axis("off")
    fig.suptitle("%s - %s: %d objects (arivis export, %d planes, every %d. plane projected)" % (sample, method, n_obj, nz, z_step), fontsize=20)
    fig.tight_layout()
    png = os.path.join(os.path.dirname(os.path.abspath(sis)), "%s_%s_ortho.png" % (sample, method))
    fig.savefig(png, dpi=30)                                  # ~900 px wide: small enough to preview anywhere
    plt.close(fig)
    log("  %s: %d objects -> %s" % (sample, n_obj, png))
    return png, n_obj


def main(argv=None):
    ap = argparse.ArgumentParser(prog="arivis-batch")
    ap.add_argument("documents", nargs="+", help=".sis files")
    ap.add_argument("--method", default="gc_subtraction")
    ap.add_argument("--ortho-only", action="store_true", help="skip arivis, only render from existing labels")
    a = ap.parse_args(argv)
    for sis in a.documents:
        print("== %s" % sis, flush=True)
        if not a.ortho_only:
            run_document(sis, a.method, log=lambda m: print(m, flush=True))
        render_ortho(sis, a.method, log=lambda m: print(m, flush=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
