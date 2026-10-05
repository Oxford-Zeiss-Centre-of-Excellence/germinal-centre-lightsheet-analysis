# arivis Pro 4.4 Python Segmenter: hard-won gotchas

Everything here was found by experiment against arivis Pro 4.4.0 (external Python 3.8 from the pixi env).
Each rule is pinned by a test, so a regression fails loudly. Read this before touching
`src/gcseg_arivis/generate.py` or the generated scripts.

## 1. "Parameters do not show up" - the arivis script parser is picky  (the crazy bug)

arivis builds the operation's parameter panel by importing the script and reading `main.arivis_param`,
but the script **silently yields zero parameters** (no error, no log line) if any of these hold:

| Rule | Breaks (no parameters) | Works |
|---|---|---|
| `main()` must have **no default values** | `def main(a=1, b=2):` | `def main(a, b):` (arivis passes every UI value) |
| **No alias** for `param_range` | `PR = arivis_parameter.param_range` ... `PR(2, 1, 8)` | literal `arivis_parameter.param_range(2, 1, 8)` |
| Decorator **layout** | `@add_arivis_parameters(` + newline + args + lone `)` line; backslash continuations | args start on the `(` line, further args on following lines, closing `)` ends the last arg line; or all on one line |

Python-wise all the "broken" forms are valid and the tests that call `main()` pass - only arivis's own
parser rejects them. `generate.py` emits the working layout (see its docstring); `test_adapter.py` pins:
`test_script_follows_arivis_extractor_rules`, `test_decorator_layout_matches_what_arivis_can_parse`,
`test_arivis_parameter_extraction_replay`; and `tests/adapters_arivis/test_live_arivis.py` checks the real thing.

Other extractor facts (from the extractor script embedded in `AnalysisOperationsUI.Python.dll`):
- it prints one hand-built JSON line per parameter to **stdout**: never print to stdout at import time, and keep
  descriptions free of `"` and `\`;
- allowed types: str, int, float, bool, `param_range` (float bounds -> float slider), `param_file`;
- a `param_range` must expose only `Value/Min/Max`; ranges may be negative (`param_range(0, -6, 6)`).

Parameters are extracted when a script is **set on the operation** (GUI pick or API `ScriptFilePath`).
Importing a `.pipeline`/`.zpipeline` leaves `Parameters: null`; re-select the script (see `arivis_pixi_setup.md`).

## 2. Exit code -1066598273 (0xC06D007F) - crash in scipy/skimage

arivis starts `python.exe` directly, **without activating the conda/pixi env**, so `<env>\Library\bin` (LAPACK/MKL DLLs) is
not on PATH. numpy imports fine; `scipy.linalg` (via `skimage.measure`) then dies with a Windows fatal exception.
Fix: `gcseg_arivis.env.prepare_dll_search_path()` runs first in `main()`. Pinned by
`test_script_imports_in_stripped_environment` (subprocess with no PATH). Plain `import skimage` will NOT reproduce it
(lazy loading) - import `skimage.measure`.

## 3. Scripts must be self-contained (bundles)

A `.zpipeline` stores only the script file(s) listed in its `pipeline.spec`; sibling modules are not bundled and arivis
extracts the bundle next to the `.sis` (`data\<sample>\<pipeline>\operation-2\`). So generated scripts import
installed packages only (`gcseg`, `gcseg_arivis`, both editable-installed in the pixi default env), never relative files.

## 4. Pixel size

The arivis pixel size is the source of truth (verify it in the GUI). A `.sis` made from a TIFF without unit info reports
1.0 um voxels, which silently breaks every um-based parameter; the bridge logs a WARNING for exactly (1,1,1).
`adv_voxel_xy_um` / `adv_voxel_z_um` (default 0 = use the image) are an escape hatch - do not hard-code values.

## 5. Environment

- arivis 4.4 external interpreter = **Python 3.8** (pixi default env). The `headless` env (3.12, Zarr v3) must never be
  given to arivis (its `pip` is also not usable by "Install arivis package").
- The arivis wheel is installed from `C:\Program Files\arivis Pro\Python3\dist\...whl` (pixi pypi dependency).

## 6. Debugging recipe (the live loop)

arivis can be driven from Python while it is running (IPC handshake via the `arivis` package; entry point
`App.get_active_viewer().get_document()`). `pixi run arivis-params <script.py>` creates a throw-away pipeline
`gcseg_debug`, sets the script, prints the parameters arivis extracted, and cleans up. To bisect a failing script:
write variants, set each via `Operation.set_property_value("ScriptFilePath", path)`, poll `get_property_names()`
(extracted parameters appear as extra properties) - this is how bugs in section 1 were found in minutes.
Gotchas of the loop: arivis refuses to delete the *active* pipeline (switch away first); reset `ScriptFilePath` to `""`
between variants; don't name a scratch file `bisect.py` (it shadows the stdlib module).
Runtime log of real runs: `%TEMP%\gcseg_arivis.log`; arivis's own: `%APPDATA%\arivis\Vision4D x64\error.log`, `scripting.log`.

## 7. Write style (from ZEISS's Cellpose Python Segmenter example)

`create_segments(labels, Bounds3D)` per tile inside `segment_builder.at_timepoint(t)`; arivis merges objects across
tiles. Progress via `context.notify_progress(percent)`. Labels uint16/uint32 (not int64).

## 8. Performance: the arivis pipe is the bottleneck, not CPU/GPU  (measured on T1014F, 1364x2560x2160 x 2 ch)

- `read_imagedata` runs over one single-threaded IPC pipe: **~80-110 MB/s at full resolution** (~170 MB/s when the
  Input ROI is scaled). Reading 30 GB therefore takes ~5-6 minutes, during which CPU, GPU and disk all look idle.
- Biggest lever: **Input ROI > Scaling** (e.g. 50 %, "Include Z" on). arivis then serves a down-sampled volume
  (50 %: bounds halve, pixel size doubles -> `get_pixel_size()` already returns 9.588/9.588/4.0 um) = 8x less data.
  The script reads the (scaled) voxel size from the API, so um-based parameters stay correct. Use script binning
  (`Bin XY/Z`) = 1 when the Input ROI is already scaled. `get_scaled_input()` does not exist in the 4.4 Python API.
- Reads must stay on ONE thread (one pipe); the runner overlaps binning with the next read on a pool, filters are
  z-chunked on threads (exactly equal to the serial results; tests in `tests/lib/test_parallel.py`).
  Measured on a 220 MB stand-in: binning 3.8x, shading flatten 3.7x, gaussian 1.8x, **EDT erosion only 1.5x (and it is the
  slowest compute step)**. A GPU (Quadro P4000, 8 GB, CUDA 12-capable) could take over gaussian/EDT, but only after
  the I/O problem is solved, and cupy for Python 3.8 is capped at the 12.x series.
- A pipeline run started through the API (`run_all`) had a fixed ~90-115 s overhead before `main()` started on this
  17 GB document; runs from the GUI start immediately. Don't read speed conclusions from API-run wall clocks.

## 9. The "Could not show output for Operation ..." dialogs

Not caused by our script. They are a `NullReferenceException` inside arivis's own GUI
(`AnalysisViewPanel.InternalShowVoxelOutput -> StackViewModelCommands.SetZoom -> RaiseContextChanged`), raised when
storage-changed events make the Analysis panel redraw an operation output. Our scripted API activity on the user's
open document (creating/activating/deleting pipelines, running scaled/cropped temp pipelines) triggers it for the
user's pipelines. Mitigations in `live.py`: switch pipeline only once (back to the one that was active), bind the temp
pipeline's Input ROI to the image set (`ImageSetId` '' logs "Image set '' not found"), and avoid scripted runs on the
user's working document - use a small dedicated test document for end-to-end runs.

## 10. Other API facts

- Parameter widgets follow the **Python type of the default** (as in ZEISS's Cellpose script): `str` -> text box,
  `int`/`float` -> spin box, `bool` -> check box, `param_range` -> spin box with limits, `param_file` -> file picker.
  There is no combobox / slider / channel picker / ruler widget; channel numbers are plain spin boxes (validate at run time).
- arivis calls `main(Name = value, ...)` **by keyword**: parameter names must be valid Python identifiers
  (so `Seed_threshold`, not `Seed [strict]`); put units/ranges in the bracketed hover text.
- `Input ROI` properties via API: `Bounds` (dict; setting it from Python did NOT take effect), `CropToBounds`,
  `Scaling`, `ScalingIncludeZ`, `Channels`, `ImageSetId`. Python Segmenter: `ScriptFilePath` (note: XML key is
  `ScripFilePath`), `ObjectNamePattern`; extracted parameters appear as extra properties.
- Only status API: `OperationContext.notify_progress(percent)` (no text). Text goes to stdout/`gcseg_arivis.log`.

## 11. Input ROI scaling writes a scaled COPY of the data (disk space!)

With Input ROI > Scaling below 100 %, arivis materialises the scaled input as a new document
`<sample>-Input ROI (n).sis` in **Preferences > Analysis > "Folder for new analysis documents"** (default:
`C:\Users\<user>\Documents`). One per run: ~3.8 GB for T1014F at 50 %. They are not cleaned up, and when the disk
fills the next run hangs silently (the script never starts, no error). Set that folder to a data drive and delete old
`*-Input ROI*` copies from time to time (the one belonging to an open document is locked).

## 12. Importing/activating pipelines through the API on a document shown in the GUI can crash arivis

`Document.import_pipeline` / `set_active_pipeline` from an external Python client on a document whose window has the
Analysis panel open left arivis 4.4 in an inconsistent state (`NullReferenceException` in
`arivis.analysis.core.Pipeline.IndexOf`, raised from `AnalysisPropertyViewContext.RaiseContextChanged` on zoom /
window close). It first shows "Could not show output for Operation ..." dialogs, then the app dies with
"Exception not handled by application" (seen twice, 2026-10-02). Safe pattern: import and run pipelines in the GUI;
render QA from the run folder each run saves (`pixi run arivis-ortho --raw <data>`). The API-driven batch runner
(`arivis-batch`) was removed for this reason; for unattended runs use the headless front end on the OME-Zarr. The live
parameter test (`arivis-regress`, a throw-away pipeline, no run) has not triggered it.

## 13. Saved pipelines keep old parameter VALUES when the script changes

A pipeline stores each Python Segmenter parameter's value (`Parameters` list). When the script gains a parameter or
changes a default, arivis keeps the stored values for existing names and gives new names their default. That mix
can be invalid: after `Local contrast sigma` (default 150 -> z-score feature) was added, a pipeline saved with the
old `Seed 0.5 / Grow 0.3` (excess-fraction values) segmented nearly all of T1014F (2026-10-02). Rules: re-import the
regenerated `.zpipeline` after a parameter change (or reset the values in the GUI), and make methods refuse
inconsistent combinations - `gc_subtraction.check_thresholds` raises a clear error instead of running.

## 14. What a running Python Segmenter can and cannot do (probe, 2026-10-02)

`adapters/arivis/probes/qt_probe.py` (results in `%TEMP%\gcseg_qt_probe.txt`):
- **PyQt5 windows work** inside a run (pixi env has `pyqt 5.15`); arivis waits while the window is open (29 s, no timeout).
- **No app-level API inside a run:** `arivis.App.get_active_viewer()` fails with "Remote type arivis.App not found", so the
  script cannot learn its document's path. Per-sample config must be matched by image-set name or passed explicitly.
- `get_scaled_input(factor)` is a method of the **OperationContext** (`ctx.get_scaled_input`), not of the input storage.
- `bool` decorator defaults (`Show_window=True`) render as check boxes.

## 15. Import order: numeric stack BEFORE PyQt5

Importing `PyQt5` first changes the Windows DLL search order; a later `scipy.linalg` import (pulled in by
`skimage.measure` / `skimage.color`) then dies with the same `0xC06D007F` as in section 2, silently killing the process
(even pytest). `gcseg_studio.app` therefore imports numpy, scipy.linalg and scikit-image before Qt. Any caller must
import `gcseg_studio` (or `scipy.linalg`) before its own `from PyQt5 import ...`.

## 16. Keep the QApplication referenced

If the return value of `QApplication(...)` is dropped, PyQt garbage-collects it at once. The next widget then kills
the process with `0xC0000409` and no traceback, not even with `-X faulthandler`. `gcseg_studio.app.app_instance()`
keeps it in a module global, so callers may ignore the return value. The Qt test runs in a subprocess for the same
reason: a hard crash there fails one test instead of the whole pytest run.
