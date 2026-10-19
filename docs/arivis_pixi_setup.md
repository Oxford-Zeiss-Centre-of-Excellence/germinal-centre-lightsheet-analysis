# arivis Pro 4.4 front end: setup and use

The arivis adapter (`src/gcseg_arivis/`, generated `adapters/arivis/`) runs the same method as the headless front end
inside an arivis pipeline. It sits beside `gcseg_headless`: same per-sample YAML, same runner, same run folder.

## Install (once per machine)

```powershell
powershell -ExecutionPolicy ByPass -c "irm -useb https://pixi.sh/install.ps1 | iex"   # pixi; then a new terminal
git clone git@github.com:Oxford-Zeiss-Centre-of-Excellence/Arivis-Germinal-Centre.git
cd Arivis-Germinal-Centre
pixi install            # Python 3.8 env with gcseg + the arivis wheel (from your arivis install)
pixi run test           # offline tests; should all pass (GPU tests are skipped)
pixi run arivis-check   # all OK; prints the python.exe path for arivis
pixi install -e gpu     # optional: NVIDIA GPU env (cupy 12), see "Which interpreter"
```

The arivis wheel is referenced in `pixi.toml` as
`C:/Program Files/arivis Pro/Python3/dist/arivis_vision4d-4.4.0.25505-py3-none-any.whl`. If arivis is installed
elsewhere or is a different 4.4 build, edit that path (`dir "C:\Program Files\arivis Pro\Python3\dist"`) before
`pixi install`. If disk space on C: is tight, set `PIXI_CACHE_DIR` to a folder on another drive first.

**Which interpreter.** Both envs are Python 3.8 with the same packages and give the same results.

| Env | arivis External Python Interpreter | Use |
|---|---|---|
| `default` (**recommended**) | `<repo>\.pixi\envs\default\python.exe` | Used for the validated runs; no CUDA dependency |
| `gpu` (optional) | `<repo>\.pixi\envs\gpu\python.exe` | NVIDIA GPU via cupy 12. Only ~10 % faster overall, because the arivis data pipe dominates; falls back to CPU |

Never give arivis the `headless` env (Python 3.12).

## Run the shipped pipeline

1. Open your `.sis`. In the Analysis panel, **import** `adapters/arivis/pipelines/gc_subtraction.zpipeline`:
   Input ROI > Python Segmenter - GC subtraction > Store Objects. The panel only holds the channels, `Config_file`,
   `Open_GC_Studio` and the GPU switch. The method parameters live in the sample's `<sample>.gcseg.yaml`.
2. Check the Input ROI **Scaling**. It ships at 50 %, which sends 8x less data over the slow script pipe.
3. Run. The script loads the YAML (from `Config_file`, or by the data's shape fingerprint when that is empty) and
   appends a `run` entry to it. Tick `Open_GC_Studio` to tune on a crop of the arivis data before the run (Cancel
   aborts). Each run also saves a run folder to `runs/<sample>/` when a sample config is loaded, else
   `runs/<time>_gc_subtraction/` (`gcseg.runs` format).
4. QA: `pixi run arivis-ortho --raw data/<sample>.tif` (or the sample's `.ome.zarr`) renders `ortho_green.png` and
   `ortho_labels.png` into the newest run folder. For the rotating GIFs, use `pixi run render runs/<run> --raw ...`
   (headless env, see `docs/headless.md`).

The run log is written to `%TEMP%\gcseg_arivis.log`.

**Exporting a pipeline from arivis:** leave **"include entire folder" off** (see the end of this page).

arivis Pro 4.4 runs Python Segmenter scripts in an *external interpreter* that must be **Python 3.8**
with `numpy`, `pywin32` and the arivis wheel. The pixi default environment of this repo is exactly that,
and also has `gcseg` installed (editable), so scripts pick up code changes without reinstalling.

## Interpreter setup in detail

1. `pixi install` in the repo root.
2. `pixi run arivis-check` - all lines should say OK; it prints the interpreter path, e.g.
   `...\RM\.pixi\envs\default\python.exe`.
3. In arivis: **Extras > Preferences > Scripting > Python Environment**
   - choose **External Python Interpreter**, paste that path (or **...** and browse to it);
   - click **Test Environment** (must succeed). If it complains about the arivis package, click
     **Install arivis package** (uses pip with the wheel from `C:\Program Files\arivis Pro\Python3\dist`).
4. **Extras > Preferences > Analysis > "Folder for new analysis documents"**: choose a folder on a data drive.
   Input ROI scaling writes a scaled copy of the data there on every run (see `arivis_gotchas.md` section 11).
5. OK. (Do not modify arivis's built-in Python.)

## Run a method in a pipeline

1. Open `data\<sample>\<sample>.sis`.
2. Analysis panel: **Input ROI** (Channels: all, Scaling 100 %) -> **Add operation > Segmentation > Python
   Segmenter** -> **Store Objects**.
3. In Python Segmenter pick the script `adapters\arivis\scripts\gc_subtraction.py`.
4. Parameters appear in the operation: channel pickers and basic thresholds first, then the
   `adv_*` advanced block (hover text says "[Advanced]"). Defaults come from the method.
5. Run. Progress is reported; objects land in the stored object set.

Or import the ready bundle `adapters\arivis\pipelines\gc_subtraction.zpipeline` (Analysis panel > pipeline menu > Import).

## Troubleshooting

| Symptom | Fix |
|---|---|
| Test Environment fails with `DLL load failed while importing win32api` | `pixi run pip install --force-reinstall pywin32` |
| `ModuleNotFoundError: gcseg` / `gcseg_arivis` | run `pixi install` (installs the repo editable into the default env) and make sure arivis points at that env |
| No parameters shown in the UI | re-select the script in the operation (see notes below); if still empty, check `%TEMP%\gcseg_arivis.log` and re-run `pixi run gen-arivis --all` |
| Exit code `-1066598273` (0xC06D007F) | the script must start with the `gcseg_arivis.env` DLL-path fix (generated scripts do); regenerate old scripts |
| "Invalid filename. Having (.) in a filename" | script file names may not contain extra dots |
| Anything else | `%APPDATA%\arivis\Vision4D x64\scripting.log` and `error.log` |

Python 3.8 only - do not point arivis at the `headless` (3.12) environment.

## Notes from first runs

- **Parameters after importing a bundle.** The generated `.zpipeline` now carries the `Parameters` list in the exact
  format arivis writes, so the panel is filled right after import. (If you hand-edit a script, arivis only re-extracts when
  the script is re-selected in the operation.) Import `adapters\arivis\pipelines\gc_subtraction.zpipeline` only - plain
  `.pipeline` files are no longer shipped because they need an absolute script path. The bundle is extracted next to the
  `.sis` (`data\<sample>\gc_subtraction\operation-2\`).
- **Speed: set Input ROI > Scaling (shipped default 50 %).** The pipe between arivis and Python moves ~100 MB/s; at 50 %
  the script receives 8x less data. Script binning (`Advanced_Bin_XY/Z`) defaults to 1 for that reason; at Scaling 100 % you
  may prefer Bin 2. Pixel size comes from the image (verify it in arivis).
- **Wrong interpreter.** "No module named gcseg_arivis" with a path under `C:\Program Files\arivis Pro\Python3` means the script
  ran in arivis's built-in Python (e.g. started from the Operation Script Editor, or the preference was reset). Set
  Preferences > Scripting > External Python Interpreter to the path from `pixi run arivis-python`.
- **Uncalibrated images.** If the `.sis` reports 1.0 um voxels, every um-based parameter is wrong. Set
  `adv_voxel_xy_um` / `adv_voxel_z_um` (M434F: 4.794 / 2.0 um) or fix the calibration in arivis.
- **Progress bar:** reading 0-25 %, method 25-70 %, writing 70-100 %.
- **Diagnostics:** every run appends to `%TEMP%\gcseg_arivis.log` (input bounds, pixel size, per-step method progress,
  object count, slabs written, full traceback on error). Send that file when something looks off.
- **Write style** follows ZEISS's Cellpose example: `create_segments(labels, Bounds3D)` per tile inside
  `at_timepoint`; arivis merges objects across tiles.

## Exporting a pipeline: "include entire folder" - leave it OFF

Both export options were compared on the same pipeline. With it ON, arivis also bundles the script folder's
`__pycache__\*.cpython-38.pyc` (machine-specific bytecode, stale as soon as the script changes); nothing else differs.
The generated scripts are self-contained (they import the installed `gcseg`/`gcseg_arivis` packages, never sibling
files), so the folder is never needed. The shipped `gc_subtraction.zpipeline` is generated from such an export
(`adapters/arivis/pipelines/_template.zpipeline`): Input ROI (50 %) > Python Segmenter - GC subtraction > Store Objects.
There is no export node: the script saves its own labels as a run folder, which the shared renderers read.
