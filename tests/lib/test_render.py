"""Run-folder format + ortho renderer from a TIFF raw (runs in the py3.8 arivis env too, no zarr/pyvista needed)."""
import os

import numpy as np
import pytest

tifffile = pytest.importorskip("tifffile")

from gcseg import runs
from gcseg.render import grid, ortho


def test_run_folder_roundtrip_and_ortho_from_tiff(phantom, tmp_path):
    from skimage.measure import label
    ch1, ch2, truth = phantom
    up = lambda a: np.repeat(np.repeat(np.repeat(a, 2, 0), 2, 1), 2, 2)
    raw = str(tmp_path / "S.tif")
    tifffile.imwrite(raw, np.stack([up(ch1), up(ch2)], axis=1), imagej=True, resolution=(1 / 4.8, 1 / 4.8),
                     metadata={"spacing": 2.0, "unit": "micron", "axes": "ZCYX"})
    lab = label(truth).astype(np.uint16)
    meta = {"method": "gc_subtraction", "channels_0based": {"gc": 1, "ref": 0}}
    meta.update(runs.grid_meta(up(ch1).shape, (2.0, 4.8, 4.8), (2, 2, 2)))       # full-res input, labels binned 2x
    run = runs.save_run(lab, meta, root=str(tmp_path / "runs"))
    assert runs.latest_run(str(tmp_path / "runs")) == run
    labels, m = runs.load_run(run)
    assert (labels == lab).all() and m["n_objects"] == 3 and m["voxel_um_zyx"] == [4.0, 9.6, 9.6]
    vol = grid.raw_on_grid(raw, labels, m)
    assert (vol == ch2).all()                                    # nearest sample of the 2x upsampled stack
    paths = ortho.render(run, raw, title="S")
    assert all(os.path.getsize(p) > 5000 for p in paths)


def test_label_colours_avoid_green():
    import colorsys
    lut = ortho.label_colors(500)
    hues = np.array([colorsys.rgb_to_hsv(*c)[0] for c in lut[1:]])
    assert not ((hues > 0.2) & (hues < 0.45)).any() and (lut[0] == 0).all()


def _phantom_run(phantom, tmp_path):
    from skimage.measure import label
    ch1, ch2, truth = phantom
    raw = str(tmp_path / "S.tif")
    tifffile.imwrite(raw, np.stack([ch1, ch2], axis=1), imagej=True, resolution=(1 / 9.6, 1 / 9.6),
                     metadata={"spacing": 4.0, "unit": "micron", "axes": "ZCYX"})
    meta = {"method": "gc_subtraction", "sample": "S", "channels_0based": {"gc": 1, "ref": 0}}
    meta.update(runs.grid_meta(ch1.shape, (4.0, 9.6, 9.6), (1, 1, 1)))
    return runs.save_run(label(truth).astype(np.uint16), meta, root=str(tmp_path / "runs")), raw


def test_objects_csv_fiji_tiffs_and_montage(phantom, tmp_path):
    import csv
    from gcseg.render import fiji, montage, objects
    run, raw = _phantom_run(phantom, tmp_path)
    rows = list(csv.DictReader(open(objects.render(run))))
    assert len(rows) == 3 and {r["flag"] for r in rows} <= {"ok", "non-compact", "elongated"}
    vol = sum(float(r["volume_um3"]) for r in rows)
    assert abs(vol - (phantom[2].sum() * 4.0 * 9.6 * 9.6)) < 1.0
    p_img, p_lab, p_roi = fiji.render(run, raw, max_mb=0.2)
    with tifffile.TiffFile(p_img) as tf:
        assert tf.series[0].axes == "ZCYX" and tf.imagej_metadata["unit"] == "um"
        img = tf.asarray()
    lab = tifffile.imread(p_lab)
    assert img.shape[0] == lab.shape[0] and img.shape[2:] == lab.shape[1:] and img.nbytes <= 0.2e6
    assert set(np.unique(lab)) <= {0, 1, 2, 3}
    paths = montage.render(run, raw, grid=2, tile_px=64)
    assert len(paths) == 1 and os.path.getsize(paths[0]) > 2000


def test_fiji_factors_fit_budget_and_stay_near_isotropic():
    from gcseg.render.fiji import factors_for
    f = factors_for((902, 1280, 1080), (4.0, 9.5888, 9.5888), 250e6)
    assert f[1] == f[2] and np.prod([-(-s // k) for s, k in zip((902, 1280, 1080), f)]) <= 250e6
    assert factors_for((10, 10, 10), (1.0, 1.0, 1.0), 1e6) == (1, 1, 1)


def test_run_folder_named_by_sample_and_replaced_on_rerun(tmp_path):
    import time
    root = str(tmp_path / "runs")
    lab = np.zeros((4, 5, 6), np.uint16)
    lab[1:3, 1:3, 1:3] = 1
    a = runs.save_run(lab, {"method": "m", "sample": "M434F"}, root=root)
    assert os.path.basename(a) == "M434F"
    open(os.path.join(a, "stale.png"), "w").close()
    time.sleep(0.05)
    b = runs.save_run(lab * 2, {"method": "m", "sample": "T1014F"}, root=root)
    time.sleep(0.05)
    assert runs.save_run(lab, {"method": "m", "sample": "M434F"}, root=root) == a
    assert not os.path.exists(os.path.join(a, "stale.png"))          # whole folder replaced
    assert runs.latest_run(root) == a and os.path.isdir(b)            # newest written, not name order
    os.makedirs(os.path.join(root, "notes"))
    with pytest.raises(FileExistsError):
        runs.save_run(lab, {"method": "m", "sample": "notes"}, root=root)
    assert os.path.basename(runs.save_run(lab, {"method": "m"}, root=root)).endswith("_m")   # unknown sample


def test_results_txt_and_summary(phantom, tmp_path):
    import csv
    import json
    from gcseg.render import results
    run, raw = _phantom_run(phantom, tmp_path)
    p_txt, p_sum = results.render(run, raw)
    r = json.load(open(os.path.join(run, "results.json")))
    assert r["n_gc"] == 3 and r["spleen_volume_mm3"] > r["gc_volume_total_mm3"] > 0
    assert abs(r["gc_volume_fraction_pct"] - 100 * r["gc_volume_total_mm3"] / r["spleen_volume_mm3"]) < 1e-9
    assert "Number of GCs" in open(p_txt).read()
    rows = list(csv.DictReader(open(p_sum)))
    assert len(rows) == 1 and rows[0]["sample"] == "S" and rows[0]["n_gc"] == "3"


def test_delivery_zip_has_everything(phantom, tmp_path):
    import zipfile
    from gcseg.deliver import deliver
    run, raw = _phantom_run(phantom, tmp_path)
    meta_path = os.path.join(run, "run.json")
    import json
    meta = json.load(open(meta_path))
    meta["source"] = raw
    json.dump(meta, open(meta_path, "w"))
    for g in ("volume.gif", "surfaces.gif"):                       # GIFs need pyvista: stand-ins keep this test fast
        open(os.path.join(run, g), "wb").write(b"GIF89a")
    z = zipfile.ZipFile(deliver(run))
    names = set(z.namelist())
    for f in ("README.txt", "results.txt", "results.json", "objects.csv", "ortho_green.png", "ortho_labels.png",
              "volume.gif", "surfaces.gif", "fiji_image.tif", "fiji_labels.tif", "montage/montage_001.png"):
        assert "S/" + f in names, f
    assert "all_samples_summary.csv" in names and z.testzip() is None


def test_imagej_roi_bytes_follow_roidecoder_layout(tmp_path):
    """Fields at ImageJ RoiDecoder offsets (checked against the reference reader `roifile` during development)."""
    import struct
    import zipfile
    from gcseg.render.fiji import write_rois
    from gcseg.render.imagej_roi import encode_polygon
    b = encode_polygon([10.5, 20.5, 20.5], [5.5, 5.5, 15.5], "GC0007-z003", z=3, stroke_argb=0xFF00E5FF)
    assert b[:4] == b"Iout" and struct.unpack(">h", b[4:6])[0] >= 222 and b[6] == 0          # polygon
    top, left, bottom, right, n = struct.unpack(">4hH", b[8:18])
    assert (top, left, bottom, right, n) == (5, 10, 16, 21, 3)
    assert struct.unpack(">H", b[50:52])[0] & 128                                              # sub-pixel
    xf = struct.unpack(">3f", b[64 + 12:64 + 24])
    assert xf == (10.5, 20.5, 20.5)
    h2 = struct.unpack(">i", b[60:64])[0]
    c, z, t, name_off, name_len = struct.unpack(">5i", b[h2 + 4:h2 + 24])
    assert (c, z, t) == (0, 3, 0) and b[name_off:name_off + 2 * name_len].decode("utf-16-be") == "GC0007-z003"
    lab = np.zeros((3, 20, 20), np.uint16)
    lab[1, 4:9, 4:9] = 5
    lab[1, 12:15, 12:15] = 5                                                     # second piece on the same slice
    lab[2, 4:9, 4:9] = 5
    path, n_roi, n_obj = write_rois(lab, str(tmp_path / "r.zip"))
    assert n_obj == 1 and sorted(zipfile.ZipFile(path).namelist()) == ["GC0005-z002.roi", "GC0005-z002b.roi",
                                                                      "GC0005-z003.roi"]
