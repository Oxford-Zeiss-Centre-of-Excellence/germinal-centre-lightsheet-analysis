"""Live regression against a RUNNING arivis Pro (marker `arivis`; skipped when none is reachable).

    pixi run arivis-regress

Uses a throw-away pipeline (see gcseg_arivis.live); the open document is left unchanged."""
import os

import pytest

from gcseg_arivis import generate, live
from gcseg_arivis.ui_spec import ui_params

pytestmark = pytest.mark.arivis


@pytest.fixture(scope="module")
def doc():
    try:
        return live.get_document()
    except Exception as e:                      # noqa: BLE001
        pytest.skip("no reachable arivis Pro with an open document: %s" % e)


def test_arivis_extracts_all_parameters_of_generated_script(doc):
    with live.temp_pipeline(doc) as pipe:
        op = live.add_python_segmenter(pipe)
        got = live.extracted_parameters(op, generate.script_path("gc_subtraction"))
    expected = {u.ui_name: u.default for u in ui_params("gc_subtraction")}
    assert set(got) == set(expected), "arivis shows %s; see docs/arivis_gotchas.md" % sorted(got)
    assert all(float(got[k]) == float(v) for k, v in expected.items())


def test_probe_script_extracts_parameters_control(doc):
    """Control: if this fails the arivis install / interpreter is broken, not our script."""
    probe = os.path.join(generate.ASSETS, "probes", "param_probe.py")
    with live.temp_pipeline(doc) as pipe:
        got = live.extracted_parameters(live.add_python_segmenter(pipe), probe)
    assert len(got) == 8
