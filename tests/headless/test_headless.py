"""Headless front end on a phantom OME-Zarr: segment -> run folder -> ortho PNGs -> rotating GIFs.
Needs the `headless` env (zarr v3, pyvista); skipped elsewhere."""
import json
import os

import numpy as np
import pytest

zarr = pytest.importorskip("zarr")

from gcseg import runs
from gcseg.render import grid, ortho

FAST_PARAMS = dict(min_vol_um3=5e4, edge_margin_um=20.0, level_sigma_um=200.0)
VOX = (2.0, 4.8, 4.8)                       # level 0 of the phantom zarr; level 1 = the phantom's own grid


def write_ome_zarr(path, chans, voxel_um, levels=2):
    """Minimal OME-Zarr 0.5 like gcseg_headless.to_zarr (axes t,c,z,y,x, 2x pyramid by striding)."""
    g = zarr.open_group(path, mode="w", zarr_format=3)
    data = np.stack(chans)[None]
    ds = []
    for k in range(levels):
        a = data[:, :, ::2 ** k, ::2 ** k, ::2 ** k]
        g.create_array(str(k), data=np.ascontiguousarray(a), chunks=(1, 1, 16, 64, 64))
        ds.append({"path": str(k), "coordinateTransformations": [
            {"type": "scale", "scale": [1, 1] + [v * 2 ** k for v in voxel_um]}]})
    g.attrs["ome"] = {"version": "0.5", "multiscales": [{"name": "S", "datasets": ds, "axes": [
        {"name": n, "type": t} for n, t in zip("tczyx", ["time", "channel", "space", "space", "space"])]}]}
    return path


@pytest.fixture(scope="module")
def sample(phantom, tmp_path_factory):
    from gcseg_studio.config import SampleConfig
    ch1, ch2, _ = phantom
    up = lambda a: np.repeat(np.repeat(np.repeat(a, 2, 0), 2, 1), 2, 2)
    d = tmp_path_factory.mktemp("S")
    path = write_ome_zarr(str(d / "S.ome.zarr"), [up(ch1), up(ch2)], VOX)
    cfg = SampleConfig.for_data(path)
    cfg.set(params=FAST_PARAMS, framework={"slab_z": 24})
    cfg.save(event="test")
    return path


@pytest.fixture(scope="module")
def run(sample, tmp_path_factory):
    from gcseg_headless.segment import segment
    return segment(sample, root=str(tmp_path_factory.mktemp("runs")), log=lambda m: None)


def test_segment_writes_run_folder_and_yaml_history(sample, run):
    from gcseg_studio.config import SampleConfig
    labels, meta = runs.load_run(run)
    assert meta["n_objects"] == labels.max() == 3 and meta["front_end"] == "headless"
    assert meta["source_level"] == 1 and list(labels.shape) == meta["labels_shape_zyx"]
    assert meta["voxel_um_zyx"] == pytest.approx([4.0, 9.6, 9.6])
    assert meta["input_bounds"]["x"] == [0, labels.shape[2] - 1]
    hist = SampleConfig.for_data(sample).data["history"]
    assert hist[-1]["event"] == "run" and hist[-1]["source"] == "headless" and hist[-1]["n_objects"] == 3


def test_raw_is_read_at_the_matching_level_and_lands_on_the_grid(sample, run, phantom):
    from gcseg.io.sources import open_for_voxel
    labels, meta = runs.load_run(run)
    assert open_for_voxel(sample, meta["voxel_um_zyx"]).level == 1             # not full resolution
    vol = grid.raw_on_grid(sample, labels, meta)
    assert vol.shape == labels.shape and (vol == phantom[1]).all()           # GC channel = ch2 of the phantom
    # a level-0 copy maps onto the same grid (2x finer raw, nearest sample at the voxel centre)
    from gcseg.io import open_stack
    v0 = grid.sample_channel(open_stack(sample, 0), 1, labels.shape, meta)
    assert (v0 == phantom[1]).all()


def test_ortho_pngs(sample, run, tmp_path):
    paths = ortho.render(run, sample, out_dir=str(tmp_path), title="S")
    assert [os.path.basename(p) for p in paths] == ["ortho_green.png", "ortho_labels.png"]
    from PIL import Image
    a, b = (np.asarray(Image.open(p).convert("RGB")) for p in paths)
    assert a.shape == b.shape and a[..., 0].mean() < a[..., 1].mean()              # green channel only
    assert (np.abs(a.astype(int) - b).sum(-1) > 60).sum() > 100                      # outlines drawn


def test_ortho_layout_is_physically_scaled():
    vol = np.random.RandomState(0).rand(10, 30, 40).astype(np.float32)
    lab = np.zeros(vol.shape, np.uint16)
    lab[3:6, 10:20, 10:20] = 1
    rgb, (ny, nx, nz_r) = ortho.compose(vol, lab, (6.0, 3.0, 3.0))
    assert (ny, nx, nz_r) == (30, 40, 20) and rgb.shape == (30 + ortho.GAP + 20, 40 + ortho.GAP + 20, 3)


def test_orbit_turns_about_the_vertical_longest_axis():
    from gcseg.render.volume import _orbit
    ext = np.array([300.0, 1000.0, 120.0])                                        # x, y, z: y longest, z shortest
    frames = _orbit(ext, ext / 2, 8, 2 / 3.0)
    c = ext / 2
    dirs = [np.subtract(p, c) / np.linalg.norm(np.subtract(p, c)) for p, _, _, _ in frames]
    assert all(abs(d[1]) < 1e-9 for d in dirs)                                    # always perpendicular to y
    assert np.allclose(dirs[0], [0, 0, 1])                                        # frame 0 looks down z (XY view)
    assert all(np.allclose(up, [0, 1, 0]) for _, _, up, _ in frames)              # y is vertical on screen
    assert frames[0][3] == pytest.approx(1.06 * 500)                               # long axis fits the height


def test_rotating_gifs(sample, run, tmp_path):
    pytest.importorskip("pyvista")
    from PIL import Image
    from gcseg.render import volume
    paths = volume.render(run, sample, modes=volume.MODES, out_dir=str(tmp_path), n_frames=6, size=(160, 90))
    assert [os.path.basename(p) for p in paths] == ["volume.gif", "surfaces.gif", "surfaces-only.gif"]
    for p in paths:
        im = Image.open(p)
        assert im.n_frames == 6 and im.size == (160, 90)
        frame = np.asarray(im.convert("RGB"))
        assert frame.max() > 40, p                                                  # something rendered
    vol = np.asarray(Image.open(paths[0]).convert("RGB")).astype(int)
    assert ((vol[..., 1] - vol[..., 0]) > 20).sum() > 50                           # volume is green (title is white)


def test_cli_ortho_defaults_to_latest_run_and_its_source(run, monkeypatch, capsys):
    from gcseg_headless.__main__ import main
    monkeypatch.setenv("GCSEG_RUN_DIR", os.path.dirname(run))
    main(["ortho"])
    assert os.path.exists(os.path.join(run, "ortho_labels.png"))
    with open(os.path.join(run, "run.json")) as f:
        assert json.load(f)["source"].endswith("S.ome.zarr")


def test_slices_planes_and_overview(sample, run, tmp_path):
    from gcseg.render import slices
    from gcseg import runs as R
    labels, _meta = R.load_run(run)
    zs = slices.pick_planes(labels, 5)
    assert zs == sorted(zs) and all(labels[z].any() for z in zs[1:-1])
    p = slices.render(run, sample, out_dir=str(tmp_path), n=5, log=lambda m: None)
    from PIL import Image
    assert Image.open(p).size[0] > 0
    pairs = sorted(os.listdir(str(tmp_path / "slices")))
    assert len(pairs) == len(zs) and pairs[0].startswith("xy_z")
    w = Image.open(str(tmp_path / "slices" / pairs[0])).size[0]
    assert w == 2 * labels.shape[2] + 6                       # raw | outlines side by side
