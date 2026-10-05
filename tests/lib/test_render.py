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
