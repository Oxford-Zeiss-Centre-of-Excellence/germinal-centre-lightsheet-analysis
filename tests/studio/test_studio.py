"""GC Studio: per-data YAML (load/save/validation/calibration), preview engine, and the Qt dialog off-screen."""
import os

import numpy as np
import pytest
import yaml

from gcseg_studio.config import SampleConfig, sibling_path

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_sibling_path_rules():
    assert sibling_path("d/S1/S1.ome.zarr").endswith(os.path.join("S1", "S1.gcseg.yaml"))
    assert sibling_path("d/S1.tif").endswith("S1.gcseg.yaml")


def test_yaml_roundtrip_stores_only_differences(tmp_path):
    p = str(tmp_path / "a.gcseg.yaml")
    c = SampleConfig(p)
    c.set(params={"seed": 4.0, "grow": 2.0}, framework={"use_gpu": 0}, channels={"gc": 3})   # grow 2.0 == default
    c.save(event="edit")
    doc = yaml.safe_load(open(p, encoding="utf-8"))
    assert doc["params"] == {"seed": 4.0} and doc["framework"] == {"use_gpu": 0} and doc["channels"]["gc"] == 3
    again = SampleConfig(p)
    assert again.params["seed"] == 4.0 and again.params["grow"] == 2.0 and again.channels == {"gc": 3, "ref": 1}


def test_unknown_or_out_of_range_values_are_rejected(tmp_path):
    p = tmp_path / "b.gcseg.yaml"
    p.write_text("method: gc_subtraction\nparams: {sede: 4}\n", encoding="utf-8")
    with pytest.raises(KeyError):
        SampleConfig(str(p))
    p.write_text("method: gc_subtraction\nparams: {seed: 99}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        SampleConfig(str(p))


def test_calibration_scales_to_any_view(tmp_path):
    c = SampleConfig(str(tmp_path / "c.gcseg.yaml")).set_data((1804, 2, 2560, 2160), (2.0, 4.794, 4.794))
    assert c.voxel_for((1804, 2560, 2160)) == (2.0, 4.794, 4.794)
    z, y, x = c.voxel_for((902, 1280, 1080))                                       # pyramid level 1
    assert (round(z, 3), round(y, 3), round(x, 3)) == (4.0, 9.588, 9.588)


def test_history_is_capped_and_save_is_atomic(tmp_path):
    c = SampleConfig(str(tmp_path / "d.gcseg.yaml"))
    for i in range(60):
        c.save(event="edit", n=i)
    doc = yaml.safe_load(open(c.path, encoding="utf-8"))
    assert len(doc["history"]) == 50 and doc["history"][-1]["n"] == 59
    assert not os.path.exists(c.path + ".tmp")


def test_preview_source_reads_a_tiff_crop(tmp_path):
    import tifffile
    from gcseg_studio.preview import LocalSource, default_crop
    a = np.random.RandomState(0).randint(0, 4000, (5, 2, 40, 50)).astype(np.uint16)
    p = str(tmp_path / "S.tif")
    tifffile.imwrite(p, a, imagej=True, resolution=(1 / 4.8, 1 / 4.8),
                     metadata={"spacing": 2.0, "unit": "micron", "axes": "ZCYX"})
    src = LocalSource(p)
    assert src.shape == a.shape and np.allclose(src.voxel_um, (2.0, 4.8, 4.8), rtol=1e-4)
    z0, z1, y0, y1, x0, x1 = crop = default_crop(src.shape, 16, 3)
    np.testing.assert_array_equal(src.read(1, *crop), a[z0:z1, 1, y0:y1, x0:x1])


QT_CHILD = """
import os, sys, yaml
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, {tests!r})
from gcseg_studio import app                     # first: numeric DLLs before Qt
from gcseg_studio.config import SampleConfig
from gcseg_studio.preview import ArrayReaderSource
from conftest import make_phantom
ch1, ch2, _ = make_phantom(); vols = [ch1, ch2]
src = ArrayReaderSource((ch1.shape[0], 2) + ch1.shape[1:], (4.0, 9.6, 9.6),
                        lambda c, z0, z1, y0, y1, x0, x1: vols[c][z0:z1, y0:y1, x0:x1])
cfg = SampleConfig({cfg!r})
app.app_instance()
d = app.StudioDialog(src, cfg, "phantom", run_mode=True)
assert d.wait_preview()
d.widgets["seed"].setValue(6.5)
d._changed_commit()
assert yaml.safe_load(open(cfg.path, encoding="utf-8"))["params"]["seed"] == 6.5
assert d.wait_preview() and d.result_preview is not None
assert d.result_preview["labels"].shape == d.result_preview["gc"].shape
d.reject()
print("QT_OK", d.result_preview["n_objects"])
"""


def test_studio_dialog_autosaves_on_edit(tmp_path):
    """Qt runs in its own process (Qt + pytest in one process is fragile on Windows); checks preview + auto-save."""
    import subprocess
    import sys
    code = QT_CHILD.format(tests=os.path.join(ROOT, "tests"), cfg=str(tmp_path / "e.gcseg.yaml"))
    r = subprocess.run([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True, timeout=600)
    assert r.returncode == 0 and "QT_OK" in r.stdout, r.stdout[-3000:]
