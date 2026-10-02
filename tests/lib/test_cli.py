import os

import numpy as np
import pytest

tifffile = pytest.importorskip("tifffile")

from gcseg import cli


def test_cli_run_end_to_end(phantom, tmp_path, capsys):
    ch1, ch2, truth = phantom
    f = lambda a: np.repeat(np.repeat(np.repeat(a, 2, 0), 2, 1), 2, 2)
    stack = np.stack([f(ch1), f(ch2)], axis=1)                         # ZCYX like the real data
    path = str(tmp_path / "SAMPLE.tif")
    tifffile.imwrite(path, stack, imagej=True, resolution=(1 / 4.8, 1 / 4.8),
                     metadata={"spacing": 2.0, "unit": "micron", "axes": "ZCYX"})
    cli.main(["run", "--input", path, "--method", "gc_subtraction", "--param", "min_vol_um3=5e4",
              "--param", "edge_margin_um=20", "--param", "level_sigma_um=200", "--frame", "slab_z=24"])
    out = tmp_path / "SAMPLE"
    for suffix in ("_mask_bin.tif", "_labels_bin.tif", "_mask.tif", "_MIP.png", "_params.json"):
        assert (out / ("SAMPLE_GC" + suffix)).exists(), suffix
    m = tifffile.imread(str(out / "SAMPLE_GC_mask.tif"))
    assert m.shape == stack.shape[:1] + stack.shape[2:] and m.dtype == np.uint8
    assert set(np.unique(m)) <= {0, 255} and (m > 0).sum() > 0
    cli.main(["list"])
    assert "gc_subtraction" in capsys.readouterr().out
