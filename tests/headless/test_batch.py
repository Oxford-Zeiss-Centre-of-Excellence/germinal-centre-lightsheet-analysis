"""Slice-folder -> OME-Zarr conversion and the project-manifest batch runner (headless env)."""
import csv
import json
import os

import numpy as np
import pytest

pytest.importorskip("zarr")
tifffile = pytest.importorskip("tifffile")

FAST_PARAMS = dict(min_vol_um3=5e4, edge_margin_um=20.0, level_sigma_um=200.0)
OME = ('<?xml version="1.0"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2008-02"><Image ID="Image:0">'
       '<Pixels ID="Pixels:0" DimensionOrder="XYZCT" PixelType="uint16" SizeX="{x}" SizeY="{y}" SizeZ="{z}" SizeC="2" '
       'SizeT="1" PhysicalSizeX="2.4" PhysicalSizeY="2.4" PhysicalSizeZ="1.0"/></Image></OME>')


def write_slices(folder, chans):
    """UltraII-style folder: one OME-TIFF per (channel, z), names like ..._C01_xyz-Table Z0007.ome.tif."""
    os.makedirs(folder)
    nz, ny, nx = chans[0].shape
    for c, vol in enumerate(chans):
        for z in range(nz):
            p = os.path.join(folder, "12-00-00_raw1_x-LR_UltraII_C%02d_xyz-Table Z%04d.ome.tif" % (c, z))
            tifffile.imwrite(p, vol[z].astype(np.uint16), description=OME.format(x=nx, y=ny, z=nz), metadata=None)
    return folder


@pytest.fixture(scope="module")
def slices(phantom, tmp_path_factory):
    ch1, ch2, _ = phantom
    up = lambda a: np.repeat(np.repeat(np.repeat(a, 2, 0), 2, 1), 2, 2)
    chans = [up(ch1), up(ch2)]
    root = tmp_path_factory.mktemp("raw")
    return write_slices(str(root / "raw1"), chans), chans


def test_slice_folder_converts_with_ome_voxel_and_pyramid(slices, tmp_path):
    import zarr
    from gcseg_headless.to_zarr import convert
    folder, chans = slices
    out = str(tmp_path / "S" / "S.ome.zarr")
    path, shape, vox = convert(folder, out, log=lambda m: None)
    assert path == out and not os.path.exists(out + ".tmp")
    assert shape == (chans[0].shape[0], 2) + chans[0].shape[1:]
    assert vox == (1.0, 2.4, 2.4)
    g = zarr.open_group(out, mode="r")
    np.testing.assert_array_equal(g["0"][0, 1], chans[1])
    assert g["1"].shape[2] == chans[0].shape[0] // 2
    sc = g.attrs["ome"]["multiscales"][0]["datasets"][1]["coordinateTransformations"][0]["scale"]
    assert sc[2:] == [2.0, 4.8, 4.8]


def test_slice_folder_with_missing_plane_is_refused(slices, tmp_path):
    import shutil
    from gcseg_headless.to_zarr import SliceFolderSource
    folder, _ = slices
    bad = str(tmp_path / "bad")
    shutil.copytree(folder, bad)
    os.remove(sorted(p for p in (os.path.join(bad, f) for f in os.listdir(bad)) if "_C01_" in p)[3])
    with pytest.raises(SystemExit, match="C01"):
        SliceFolderSource(bad)


def test_batch_converts_segments_and_writes_group_summary(slices, tmp_path):
    import yaml
    from gcseg_headless.batch import run_batch
    folder, _ = slices
    m = {"project": "P", "source_root": os.path.dirname(folder), "data_root": str(tmp_path / "data"),
         "runs_root": str(tmp_path / "runs"), "channels": {"gc": 2, "ref": 1}, "params": FAST_PARAMS,
         "framework": {"slab_z": 24},
         "samples": [{"id": "A", "group": "control", "source": "raw1"}, {"id": "B", "group": "treated", "source": "nope"}]}
    man = str(tmp_path / "P.yaml")
    with open(man, "w") as f:
        yaml.safe_dump(m, f)
    logs = []
    rc = run_batch(man, until="qa", log=logs.append)
    assert rc == 1                                                    # B has no source -> failed, A still done
    with open(str(tmp_path / "runs" / "batch_status.csv")) as f:
        st = {r["id"]: r for r in csv.DictReader(f)}
    assert st["A"]["status"] == "qa" and st["B"]["status"] == "failed"
    cfg = yaml.safe_load(open(str(tmp_path / "data" / "A" / "A.gcseg.yaml")))
    assert cfg["channels"] == {"gc": 2, "ref": 1} and cfg["calibration_um"] == [1.0, 2.4, 2.4]
    res = json.load(open(str(tmp_path / "runs" / "A" / "results.json")))
    assert res["group"] == "control" and res["project"] == "P" and res["n_gc"] >= 1
    with open(str(tmp_path / "runs" / "summary.csv")) as f:
        rows = list(csv.DictReader(f))
    assert rows[0]["group"] == "control" and list(rows[0])[:2] == ["sample", "group"]
    page = open(str(tmp_path / "runs" / "qc.html"), encoding="utf-8").read()   # batch ends with the QC page
    assert 'href="#A"' in page and "control" in page and "A/ortho_labels.png" in page and "not segmented yet: B" in page
    from gcseg.render import qc
    qc.render(str(tmp_path / "runs"), reference=[str(tmp_path / "runs" / "summary.csv")])   # self-reference: no flags
    assert 'class="hi"><' not in open(str(tmp_path / "runs" / "qc.html"), encoding="utf-8").read().split("<h2")[0]
    # resume: the zarr is not converted again
    logs[:] = []
    run_batch(man, only=["A"], until="convert", log=logs.append)
    assert any("not re-converting" in l for l in logs)


def test_manifest_calibration_overrides_wrong_file_metadata(slices, tmp_path):
    """The file says 2.4 um but the true pixel is 3.0 um -> zarr scales + YAML follow the manifest,
    also for a sample converted (and its YAML written) before the calibration was known."""
    import yaml
    import zarr
    from gcseg_headless.batch import run_batch
    folder, _ = slices
    m = {"project": "P", "source_root": os.path.dirname(folder), "data_root": str(tmp_path / "data"),
         "runs_root": str(tmp_path / "runs"), "samples": [{"id": "A", "group": "G", "source": "raw1"}]}
    man = str(tmp_path / "P.yaml")

    def scale(k):
        g = zarr.open_group(str(tmp_path / "data" / "A" / "A.ome.zarr"), mode="r")
        return g.attrs["ome"]["multiscales"][0]["datasets"][k]["coordinateTransformations"][0]["scale"][2:]

    def cal():
        return yaml.safe_load(open(str(tmp_path / "data" / "A" / "A.gcseg.yaml")))["calibration_um"]

    yaml.safe_dump(m, open(man, "w"))
    run_batch(man, until="convert", log=lambda s: None)                 # converted with the (wrong) file voxel
    assert scale(0) == [1.0, 2.4, 2.4] and cal() == [1.0, 2.4, 2.4]
    m["samples"][0]["calibration_um"] = [1.0, 3.0, 3.0]
    yaml.safe_dump(m, open(man, "w"))
    run_batch(man, until="convert", log=lambda s: None)                 # resume: metadata fixed, no re-conversion
    assert scale(0) == [1.0, 3.0, 3.0] and scale(1) == [2.0, 6.0, 6.0] and cal() == [1.0, 3.0, 3.0]


def test_relative_manifest_paths_are_relative_to_the_repo(tmp_path, monkeypatch):
    import yaml
    from gcseg_headless.batch import REPO, load_manifest
    man = str(tmp_path / "P.yaml")
    m = {"project": "P", "source_root": "data", "data_root": "data/P", "runs_root": "runs/P", "deliver_to": "out",
         "samples": [{"id": "A", "source": "a.tif"}]}
    yaml.safe_dump(m, open(man, "w"))
    monkeypatch.chdir(tmp_path)
    got = load_manifest(man)
    assert [got[k] for k in ("source_root", "data_root", "runs_root", "deliver_to")] == [
        os.path.join(REPO, p) for p in ("data", "data/P", "runs/P", "out")]
    m.update(source_root=str(tmp_path))
    del m["deliver_to"]
    yaml.safe_dump(m, open(man, "w"))
    got = load_manifest(man)
    assert got["source_root"] == str(tmp_path) and "deliver_to" not in got                  # absolute kept, optional


def test_example_manifest_is_valid():
    from gcseg import get_method
    from gcseg_headless.batch import REPO, load_manifest
    m = load_manifest(os.path.join(REPO, "projects", "example.yaml"))
    assert get_method("gc_subtraction").validate(m["params"])["seed"] == 4.0


def test_publish_as_folders_unpacks_each_zip_and_skips_unchanged(tmp_path):
    import zipfile
    from gcseg_headless.batch import publish
    runs = tmp_path / "runs"
    (runs / "delivery").mkdir(parents=True)
    (runs / "summary.csv").write_text("sample,n_gc\nA,3\n")
    with zipfile.ZipFile(str(runs / "delivery" / "A.zip"), "w") as z:
        z.writestr("A/results.txt", "3 GCs")
        z.writestr("A/montage/montage_001.png", b"png")
        z.writestr("all_samples_summary.csv", "x")
    dest = tmp_path / "share dest"
    m = {"deliver_to": str(dest), "runs_root": str(runs), "publish_as": "folders"}
    logs = []
    publish(m, logs.append)
    assert (dest / "A" / "results.txt").read_text() == "3 GCs"
    assert (dest / "A" / "montage" / "montage_001.png").exists() and (dest / "summary.csv").exists()
    assert not (dest / "A.zip").exists() and not (dest / "A" / "all_samples_summary.csv").exists()
    assert not [p for p in os.listdir(str(dest)) if p.startswith(".")]          # no .part / .old left behind
    logs[:] = []
    publish(m, logs.append)
    assert "(0 updated)" in logs[-1]
    m["publish_as"] = "zip"
    publish(m, logs.append)
    assert (dest / "A.zip").exists()


def test_sweep_overrides_in_memory_and_summarises(slices, tmp_path):
    import yaml
    from gcseg_headless.batch import run_batch
    from gcseg_headless.sweep import parse_grid, run_sweep
    folder, _ = slices
    m = {"project": "P", "source_root": os.path.dirname(folder), "data_root": str(tmp_path / "data"),
         "runs_root": str(tmp_path / "runs"), "channels": {"gc": 2, "ref": 1}, "params": FAST_PARAMS,
         "framework": {"slab_z": 24}, "samples": [{"id": "A", "group": "G", "source": "raw1"}]}
    man = str(tmp_path / "P.yaml")
    yaml.safe_dump(m, open(man, "w"))
    run_batch(man, until="convert", log=lambda s: None)
    ypath = str(tmp_path / "data" / "A" / "A.gcseg.yaml")
    before = open(ypath).read()
    grid = parse_grid(["seed=4,6"])
    assert run_sweep(man, grid, log=lambda s: None) == 0
    assert open(ypath).read() == before                               # sample YAML untouched
    out = tmp_path / "runs_sweep"
    assert (out / "seed-4" / "A" / "slices_xy.png").exists() and (out / "seed-6" / "A" / "results.json").exists()
    rows = list(csv.DictReader(open(str(out / "sweep_summary.csv"))))
    assert [r["setting"] for r in rows] == ["seed-4", "seed-6"]
    assert json.loads(rows[1]["params"])["seed"] == 6.0
    assert int(rows[1]["n_gc"]) <= int(rows[0]["n_gc"])               # stricter seed -> no more objects
