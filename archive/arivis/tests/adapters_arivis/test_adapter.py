"""arivis adapter tests against a FAKE arivis API (no arivis needed).

Uses the real `arivis_parameter` module (pure python, from the arivis wheel in the pixi env)
so UI-parameter legality is checked against the actual class."""
import importlib
import importlib.util
import os
import inspect
import sys
import types
from collections import namedtuple

import numpy as np
import pytest

from gcseg import FRAMEWORK_PARAMS, get_method, runner
from gcseg_arivis import generate
from gcseg_arivis.ui_spec import split_ui_values, ui_params

VOX = (4.0, 9.6, 9.6)
Bounds = namedtuple("Bounds", "x1 x2 y1 y2 z1 z2 t1 t2")
PixelSize = namedtuple("PixelSize", "x y z")
# The arivis wheel (arivis_parameter, arivis_core) ships with arivis Pro, i.e. Windows only; elsewhere these tests skip.
needs_wheel = pytest.mark.skipif(importlib.util.find_spec("arivis_parameter") is None,
                                 reason="arivis wheel not installed (Windows + arivis Pro only)")
FAST_PARAMS = dict(min_vol_um3=5e4, edge_margin_um=20.0, level_sigma_um=200.0)


def fast_ui(tmp_path):
    """UI values for main(): panel defaults + Config_file -> a YAML holding the (test-sized) method parameters."""
    from gcseg_studio.config import SampleConfig
    cfg = SampleConfig(str(tmp_path / "S.gcseg.yaml"))
    cfg.set(params=FAST_PARAMS, framework={"slab_z": 24})
    cfg.save(event="test")
    return dict({u.ui_name: u.default for u in ui_params("gc_subtraction")}, Config_file=cfg.path)


class FakeInput:
    def __init__(self, chans, origin=(0, 0, 0)):
        self.chans, self.origin = chans, origin

    def get_bounds(self):
        nz, ny, nx = self.chans[0].shape
        ox, oy, oz = self.origin
        return Bounds(ox, ox + nx - 1, oy, oy + ny - 1, oz, oz + nz - 1, 0, 0)

    def get_pixel_size(self):
        return PixelSize(VOX[2] / 2, VOX[1] / 2, VOX[0] / 2)

    def get_channel_count(self):
        return len(self.chans)

    def get_pixel_type(self):
        return "H"

    def read_imagedata(self, region, channel, t):
        (x, y, z), (sx, sy, sz) = region
        ox, oy, oz = self.origin
        a = self.chans[channel][z - oz:z - oz + sz, y - oy:y - oy + sy, x - ox:x - ox + sx]
        return a[0] if sz == 1 else a.copy()


class FakeBuilder:
    def __init__(self):
        self.calls, self.in_block = [], False

    def at_timepoint(self, t):
        outer = self

        class Ctx:
            def __enter__(s):
                outer.in_block = True

            def __exit__(s, *a):
                outer.in_block = False
        return Ctx()

    def create_segments(self, buffer, bounds):
        assert self.in_block, "create_segments outside at_timepoint"
        self.calls.append((buffer, bounds))


@pytest.fixture
def script(monkeypatch):
    pytest.importorskip("arivis_parameter", reason="arivis wheel not installed (Windows + arivis Pro only)")
    state = types.SimpleNamespace(builder=FakeBuilder(), input=None, progress=[])

    class Ctx:
        get_input = lambda s: state.input
        get_output = lambda s: object()
        notify_progress = lambda s, p: state.progress.append(p)

    ao = types.ModuleType("arivis_operation")
    ao.Operation = types.SimpleNamespace(get_context=lambda: Ctx())
    ao.SegmentBuilder = types.SimpleNamespace(segment_builder=lambda i, o: state.builder)
    monkeypatch.setitem(sys.modules, "arivis_operation", ao)
    for m in ("gcseg_arivis.bridge", "gc_subtraction"):
        sys.modules.pop(m, None)
    mod = importlib.import_module("gc_subtraction")
    yield mod, state
    for m in ("gcseg_arivis.bridge", "gc_subtraction"):
        sys.modules.pop(m, None)


def test_checked_in_script_is_current():
    path = generate.script_path("gc_subtraction")
    assert open(path, encoding="utf-8").read() == generate.render_script("gc_subtraction"), \
        "stale: run `pixi run gen-arivis --all`"


def test_ui_spec_is_the_slim_studio_panel():
    """arivis panel = channels + Config_file + Open_GC_Studio + GPU; method parameters live in the per-data YAML."""
    ups = ui_params("gc_subtraction")
    names = [u.ui_name for u in ups]
    assert names == ["GC_channel", "Reference_channel", "Config_file", "Open_GC_Studio", "Advanced_Use_GPU"]
    assert all(u.description.startswith("[") for u in ups)
    assert all(n.isidentifier() and n.isascii() for n in names)
    ch, mp, fw, extra = split_ui_values("gc_subtraction", {})
    assert ch == {"gc": 1, "ref": 0} and mp == {} and set(fw) == {"use_gpu"} and extra == {"config": "", "studio": False}
    full = [u.ui_name for u in ui_params("gc_subtraction", full=True)]
    assert "Seed_threshold" in full and len(full) > 10


def test_generated_script_parameters_are_arivis_legal(script):
    import arivis_parameter as ap
    mod, _ = script
    params, desc = mod.main.arivis_param, mod.main.arivis_param_description
    assert mod.main.is_arivis_param
    assert set(params) == set(inspect.signature(mod.main).parameters) == set(desc)
    for k, v in params.items():
        assert type(v) in (ap.param_range, str, bool), k
        if isinstance(v, ap.param_range):
            assert None not in (v.Value, v.Min, v.Max) and v.Min <= v.Value <= v.Max, k
    assert params["Config_file"] == "" and params["Open_GC_Studio"] is False


@pytest.mark.parametrize("origin", [(0, 0, 0), (100, 50, 7)])
def test_bridge_matches_library_and_covers_volume(script, phantom, origin, tmp_path):
    mod, state = script
    ch1, ch2, _ = phantom
    up = lambda a: np.repeat(np.repeat(np.repeat(a, 2, 0), 2, 1), 2, 2)
    f1, f2 = up(ch1), up(ch2)
    state.input = FakeInput([f1, f2], origin)
    mod.main(**fast_ui(tmp_path))                                                 # main() has no defaults

    nz, ny, nx = f1.shape
    ox, oy, oz = origin
    full = np.zeros(f1.shape, np.uint16)
    for buf, tile in state.builder.calls:
        sx, sy, sz = tile.x2 - tile.x1 + 1, tile.y2 - tile.y1 + 1, tile.z2 - tile.z1 + 1
        assert buf.dtype == np.uint16 and buf.shape == (sz, sy, sx)                       # (z, y, x) == tile
        assert (tile.x1, tile.y1, sx, sy) == (ox, oy, nx, ny) and 0 <= tile.z1 - oz and tile.z2 - oz < nz
        full[tile.z1 - oz:tile.z1 - oz + sz] = buf
    assert state.progress and max(state.progress) <= 100.0

    voxel_full = (VOX[0] / 2, VOX[1] / 2, VOX[2] / 2)
    chans = [f1, f2]
    labels, fac = runner.segment_binned(
        "gc_subtraction", f1.shape, voxel_full, lambda c, a, b: chans[c][a:b], {"ref": 0, "gc": 1},
        dict(min_vol_um3=5e4, edge_margin_um=20.0, level_sigma_um=200.0), {"slab_z": 24})
    expect = np.concatenate([s for _, _, s in runner.iter_fullres_labels(labels, fac, f1.shape, 24)])
    assert (full > 0).sum() > 0 and (full == expect).all()


def test_zpipeline_bundle_is_portable_and_current():
    import json
    import re
    import zipfile
    path = generate.zpipeline_path("gc_subtraction")
    assert open(path, "rb").read() == generate.render_zpipeline("gc_subtraction"), "stale: run `pixi run gen-arivis --all`"
    z = zipfile.ZipFile(path)
    assert sorted(z.namelist()) == ["operation-2/gc_subtraction.py", "pipeline.spec", "pipeline.xml"]
    spec = json.loads(z.read("pipeline.spec"))
    assert spec["operations"][0]["path"] == "zpipeline:operation-2\\gc_subtraction.py"
    xml = z.read("pipeline.xml").decode()
    assert "zpipeline:operation-2" in xml and "adapters" not in xml                 # no absolute script path
    assert 'name="Python Segmenter - GC subtraction"' in xml and '"n":"Python Segmenter - GC subtraction"' in xml
    assert spec["name"] == "GC subtraction"
    assert not [f for f in os.listdir(os.path.dirname(path)) if f.endswith(".pipeline")], "only .zpipeline bundles are shipped"
    ops = re.findall(r'<operation type-id="([^"]+)"', xml)
    assert ops == ["arivis.analysis.selection", "arivis.analysis.segmentation.PythonSegmentationScriptingOperation",
                   "arivis.analysis.store.StoreObjects", "arivis.analysis.endOfPipeline"], ops          # no filter, no export
    assert len(z.namelist()) == len(set(z.namelist()))                                # no duplicate zip entries
    assert "FeatureFilter" not in xml and "Feature Filter" not in xml            # volume filtering is done in the script
    assert not any("__pycache__" in n for n in z.namelist())                    # 'include entire folder' OFF
    assert z.read("operation-2/gc_subtraction.py").decode() == generate.render_script("gc_subtraction")
    # the bundled script must not rely on sibling files or path hacks
    src = z.read("operation-2/gc_subtraction.py").decode()
    assert "sys.path.insert" not in src and "from gcseg_arivis.bridge import run_method" in src
    assert "import numpy" not in src.split("def _import_runtime")[0]          # module level stays light


@needs_wheel
def test_script_imports_in_stripped_environment():
    """Regression: arivis starts python.exe with no env activation (no Library\bin on PATH). Without
    gcseg_arivis.env this died with Windows fatal exception 0xc06d007f inside scipy.linalg."""
    import os
    import subprocess
    code = ("import importlib, sys; sys.path.insert(0, %r); m = importlib.import_module('gc_subtraction'); "
            "assert m.main.is_arivis_param; m._import_runtime(); print('IMPORT_OK')" % os.path.dirname(generate.script_path("gc_subtraction")))
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "TEMP", "TMP") if k in os.environ}      # no PATH at all
    r = subprocess.run([sys.executable, "-c", code], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True, timeout=300)
    assert r.returncode == 0 and "IMPORT_OK" in r.stdout, (r.returncode, r.stdout[-2000:])


@needs_wheel
def test_arivis_parameter_extraction_replay():
    """Replays arivis's own ExtractParam logic (embedded in AnalysisOperationsUI.Python.dll): every parameter must
    print a valid JSON line, or the operation shows no parameters in the GUI."""
    import importlib
    import json
    import arivis_parameter as ap
    sys.path.insert(0, generate.os.path.dirname(generate.script_path("gc_subtraction")))
    sys.modules.pop("gc_subtraction", None)
    try:
        mod = importlib.import_module("gc_subtraction")
    finally:
        sys.modules.pop("gc_subtraction", None)
    sig, desc = mod.main.arivis_param, mod.main.arivis_param_description
    assert mod.main.is_arivis_param and len(sig) == len(inspect.signature(mod.main).parameters)
    for name, pr in sig.items():
        if type(pr) in (str, bool):
            v = ('"' + pr + '"') if isinstance(pr, str) else ("true" if pr else "false")
            json.loads('{"name":"%s","defaultValue":%s,"type":"%s","description":"%s"}' % (
                name, v, type(pr).__name__, desc[name]))
            continue
        assert type(pr) is ap.param_range
        members = {k: v for k, v in inspect.getmembers(pr) if not k.startswith("__")}
        assert set(members) == {"Value", "Min", "Max"}                    # any other public member -> UI skipped
        kind = "float" if isinstance(members["Min"], float) or isinstance(members["Max"], float) else "int"
        line = '{"name":"%s","defaultValue":%s,"min":%s,"max":%s,"type":"%s","description":"%s"}' % (
            name, members["Value"], members["Min"], members["Max"], kind, desc[name])
        parsed = json.loads(line)
        assert parsed["min"] <= parsed["defaultValue"] <= parsed["max"], name
        assert '"' not in desc[name] and "\\" not in desc[name], name        # would break arivis's hand-built JSON


def test_script_follows_arivis_extractor_rules():
    """Found by live bisect against arivis 4.4: with either of these, the Python Segmenter shows NO parameters."""
    import ast
    src = open(generate.script_path("gc_subtraction"), encoding="utf-8").read()
    tree = ast.parse(src)
    main = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main"][0]
    assert main.args.defaults == [] and main.args.kw_defaults == [], "main() must not have default values"
    assert "PR = " not in src and "PR(" not in src, "do not alias arivis_parameter.param_range"
    numeric = [u for u in ui_params("gc_subtraction") if not isinstance(u.default, (bool, str))]
    assert src.count("=arivis_parameter.param_range(") == len(numeric)


def test_decorator_layout_matches_what_arivis_can_parse():
    """Live bisect: parameters vanish if the decorator call starts with a bare '(' line, ends on a lone ')' line,
    or uses backslash continuations. Allowed: first argument on the '(' line, ')' closing the last argument line."""
    src = open(generate.script_path("gc_subtraction"), encoding="utf-8").read()
    lines = src.splitlines()
    for i, ln in enumerate(lines):
        if ln.startswith("@arivis_parameter."):
            assert not ln.rstrip().endswith("("), "bare '(' line: " + ln
            assert not ln.rstrip().endswith("\\"), "backslash continuation: " + ln
    assert not any(ln.strip() == ")" for ln in lines), "lone ')' line"


@needs_wheel
def test_wrong_interpreter_gives_actionable_error():
    """arivis ran the script under its built-in Python (no gcseg_arivis): the error must say what to do."""
    import subprocess
    code = """
import sys
sys.modules['gcseg_arivis'] = None
sys.modules['gcseg_arivis.env'] = None
sys.path.insert(0, %r)
import gc_subtraction as m
try:
    m._import_runtime()
except RuntimeError as e:
    print('MSG:', e)
""" % os.path.dirname(generate.script_path("gc_subtraction"))
    r = subprocess.run([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True, timeout=120)
    assert "MSG:" in r.stdout and "External Python Interpreter" in r.stdout and "pixi run arivis-python" in r.stdout, r.stdout[-800:]


def test_zpipeline_parameters_match_the_format_arivis_exports():
    """Fixture = a pipeline exported by arivis itself after selecting the script in the GUI."""
    import json
    import re
    import zipfile
    fx = os.path.join(os.path.dirname(__file__), "..", "fixtures", "gc_hysteresis_exported_by_arivis.zpipeline")
    real = zipfile.ZipFile(fx).read("pipeline.xml").decode()
    mine = zipfile.ZipFile(generate.zpipeline_path("gc_subtraction")).read("pipeline.xml").decode()
    grab = lambda xml: json.loads(re.search(r"PythonSegmentationScriptingOperation\".*?<settings>(.*?)</settings>", xml, re.S).group(1))
    real_p, my_p = grab(real)["Parameters"], grab(mine)["Parameters"]
    assert real_p and my_p
    assert all(set(p) == {"Name", "DefaultValue", "Min", "Max", "Type", "Value"} for p in my_p)
    assert set(real_p[0]) == set(my_p[0])                                    # same keys as arivis writes
    num = [p for p in my_p if p["Type"] in ("int", "float")]
    assert {type(v) for v in real_p[0].values()} == {type(v) for v in num[0].values()}
    by = {p["Name"]: p for p in my_p}
    assert by["GC_channel"]["Type"] == "int" and by["Config_file"]["Type"] == "str"
    assert by["Open_GC_Studio"]["Type"] == "bool"
    assert [p["Name"] for p in my_p] == [u.ui_name for u in ui_params("gc_subtraction")]
    assert '"Scaling": 0.5' in mine or '"Scaling":0.5' in mine                # shipped default


def test_bridge_saves_qa_run_and_ortho_renders(script, phantom, tmp_path, monkeypatch):
    """No arivis export node: the script saves its own labels; the shared renderer (gcseg.render) draws projections from them."""
    import json
    import tifffile
    from gcseg import runs
    from gcseg.render import ortho
    monkeypatch.setenv("GCSEG_RUN_DIR", str(tmp_path / "runs"))
    mod, state = script
    ch1, ch2, _ = phantom
    up = lambda a: np.repeat(np.repeat(np.repeat(a, 2, 0), 2, 1), 2, 2)
    f1, f2 = up(ch1), up(ch2)
    state.input = FakeInput([f1, f2])
    mod.main(**fast_ui(tmp_path))
    run = runs.latest_run(str(tmp_path / "runs"))
    meta = json.load(open(os.path.join(run, "run.json")))
    lab = tifffile.imread(os.path.join(run, "labels.tif"))
    assert meta["n_objects"] == lab.max() == 3 and list(lab.shape) == meta["labels_shape_zyx"]
    raw = str(tmp_path / "raw.tif")
    tifffile.imwrite(raw, np.stack([f1, f2], axis=1), imagej=True, metadata={"axes": "ZCYX"})
    assert meta["front_end"] == "arivis"
    for out in ortho.render(run, raw):
        assert os.path.getsize(out) > 10000


def test_ortho_maps_a_cropped_scaled_run_onto_the_raw_stack():
    """Crop at input offset 10 (input grid 2x coarser than raw), labels binned 2x more: label voxel 0 -> raw 40+2."""
    from gcseg.render.grid import raw_index
    idx = raw_index(3, 10, 2, 9.6, 4.8, 1000)
    assert list(idx) == [22, 26, 30]


def _phantom_input(phantom):
    ch1, ch2, _ = phantom
    up = lambda a: np.repeat(np.repeat(np.repeat(a, 2, 0), 2, 1), 2, 2)
    return FakeInput([up(ch1), up(ch2)])


def test_run_auto_saves_into_the_yaml(script, phantom, tmp_path):
    """Every arivis run appends a 'run' history entry (object count, input shape) to the per-data YAML."""
    import yaml
    mod, state = script
    state.input = _phantom_input(phantom)
    ui = fast_ui(tmp_path)
    mod.main(**ui)
    doc = yaml.safe_load(open(ui["Config_file"], encoding="utf-8"))
    last = doc["history"][-1]
    assert last["event"] == "run" and last["source"] == "arivis" and last["n_objects"] == 3
    assert doc["params"]["min_vol_um3"] == 5e4


def test_fingerprint_auto_load_without_config_path(script, phantom, tmp_path):
    """Config_file empty: the run finds the YAML via the registry fingerprint (shape/channels)."""
    import yaml
    from gcseg_studio import registry
    mod, state = script
    state.input = _phantom_input(phantom)
    shape = state.input.chans[0].shape
    ui = fast_ui(tmp_path)
    registry.remember(ui["Config_file"], (shape[0], 2, shape[1], shape[2]))
    ui["Config_file"] = ""
    mod.main(**ui)
    doc = yaml.safe_load(open(str(tmp_path / "S.gcseg.yaml"), encoding="utf-8"))
    assert doc["history"][-1]["event"] == "run"
