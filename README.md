# Arivis Germinal Centre

3D segmentation of germinal centres (GCs) in cleared, light-sheet-imaged lymphoid tissue, as a reusable
Python library (`gcseg`) with a ready-to-import **arivis Pro 4.4** pipeline and a command line.

## Contents

- [How it works](#how-it-works)
- [Quick start: arivis Pro](#quick-start-arivis-pro)
- [Per-sample parameters: GC Studio](#per-sample-parameters-gc-studio)
- [Quick start: command line](#quick-start-command-line)
- [Repository layout](#repository-layout)
- [Development](#development)
- [Documentation](#documentation)

## How it works

GCs are bright in the GC channel (ch2, green) and absent from the reference channel (ch1, red). Both channels
share the same autofluorescence, scattering and depth shading, so the reference is used as a subtraction mask
(method `gc_subtraction`):

1. **Tissue mask**: Otsu threshold on the log of both channels, largest component, holes filled.
2. **Channel normalisation**: subtract each channel's background, then fit a *local* gain
   `k = G(gc) / G(ref)` over reference-bright tissue (Gaussian, about 60 µm).
3. **Excess fraction**: `(gc - k·ref) / local GC level`. This is about 0 in surrounding tissue and follicles and high in GCs.
4. **Masked local background removal**: some regions (e.g. the central cavity of the T1014F sample) are dim in ch1 but keep a
   diffuse ch2 glow. The gain cannot be fitted there, so step 3 leaves a broad raised plateau. Without this step,
   that plateau became one huge false object. The fix subtracts the excess fraction's own local mean
   (Gaussian, `Background sigma`, 100 µm) taken over tissue voxels that are *not* likely GCs (below
   `Background peak cap`, 0.3), in two passes. A broad glow is part of its own average and cancels; a compact
   GC is excluded from the average and keeps its height. Keep the sigma larger than a GC radius; 0 turns the step off.
5. **Local contrast** (`Local contrast sigma`, 150 µm): the background-corrected excess is divided by its local robust
   spread, so each GC is judged against its own neighbourhood (a local z-score). 0 turns this off.
6. **3D hysteresis**: seed 5, grow 2 (z units; about 0.5 / 0.3 with local contrast off), inside the tissue minus a
   30 µm rim, then minimum/maximum volume, hole filling and labelling. A mismatch between mode and thresholds is refused.

Known limits: a glow with an abrupt edge can leave thin rim objects along that edge; faint GCs in dark follicles
may need a slightly lower seed threshold.

All thresholds are unitless or in µm. The voxel size is read from the image, so results do not depend on the
analysis scaling. Heavy steps run multi-threaded and give the same results as the serial code.

## Quick start: arivis Pro

Requirements: Windows, arivis Pro 4.4, [pixi](https://pixi.sh).

```powershell
# once per machine: install pixi (https://pixi.sh), then open a new terminal
powershell -ExecutionPolicy ByPass -c "irm -useb https://pixi.sh/install.ps1 | iex"

git clone git@github.com:Oxford-Zeiss-Centre-of-Excellence/Arivis-Germinal-Centre.git
cd Arivis-Germinal-Centre
pixi install            # Python 3.8 env with gcseg + the arivis wheel (from your arivis install)
pixi run test           # offline tests; should all pass (GPU tests are skipped)
pixi run arivis-check   # all OK; prints the python.exe path for the next step
pixi install -e gpu     # optional: NVIDIA GPU env (cupy 12), see "Which interpreter" below
```

> **Users never generate scripts.** The arivis script and `.zpipeline` in `adapters/arivis/` are committed
> ready-to-use and kept current by the maintainers (`pixi run gen-arivis --all`; tests fail if they are stale). After
> `git pull`, re-import the `.zpipeline` in arivis to pick up new parameters or hints. Algorithm-only changes in
> `src/` apply on the next run without re-importing.
>
> The arivis Python package is installed from the wheel that ships with arivis, referenced in `pixi.toml` as
> `C:/Program Files/arivis Pro/Python3/dist/arivis_vision4d-4.4.0.25505-py3-none-any.whl`. If arivis is installed
> elsewhere or is a different 4.4 build, edit that path (`dir "C:\Program Files\arivis Pro\Python3\dist"`) before
> `pixi install`. If disk space on C: is tight, set `PIXI_CACHE_DIR` to a folder on another drive first.

1. arivis: **Extras > Preferences > Scripting > External Python Interpreter**. Paste the printed path, then click
   **Test Environment**. Use the **default** env (see the table below).
2. arivis: **Extras > Preferences > Analysis > "Folder for new analysis documents"**: pick a folder on a data drive.
   Input ROI scaling writes a scaled copy of the data there on every run (about 4 GB per sample). The default folder,
   `C:\Users\<you>\Documents`, can fill C:, after which runs hang silently.
3. Open your `.sis`. In the Analysis panel, **import**
   [`adapters/arivis/pipelines/gc_subtraction.zpipeline`](adapters/arivis/pipelines/gc_subtraction.zpipeline).
   The bundle contains Input ROI > Python Segmenter - GC subtraction > Store Objects. The arivis panel only holds the
   channels, `Config_file`, `Open_GC_Studio` and the GPU switch; the method parameters live in the sample's
   `<sample>.gcseg.yaml` (see [GC Studio](#per-sample-parameters-gc-studio)).
4. Check the Input ROI **Scaling**. It ships at 50 %, which sends 8x less data over arivis's slow script pipe.
   Run. The script loads the YAML (from `Config_file`, or found by the data's shape fingerprint when it is empty),
   and appends a `run` entry to it. Tick `Open_GC_Studio` to tune on a crop of the arivis data before the run
   (Cancel aborts the run). Each run also saves a QA copy of its labels to `runs/<time>_gc_subtraction/`.

QA check after a run: `pixi run arivis-ortho --raw data/<sample>.tif` renders XY/XZ/YZ projections of the GC channel
with the labels from the latest `runs/` folder, written to `data/<sample>/<sample>_gc_subtraction_ortho.png`.

**Which interpreter.** Both envs are Python 3.8 with the same packages, and both give the same results.

| Env | arivis External Python Interpreter | Use |
|---|---|---|
| `default` (**recommended**) | `<repo>\.pixi\envs\default\python.exe` | Used for the validated runs; no CUDA dependency |
| `gpu` (optional) | `<repo>\.pixi\envs\gpu\python.exe` (`pixi install -e gpu`) | NVIDIA GPU via cupy 12. Only ~10 % faster overall, because arivis's data pipe dominates the run time; falls back to CPU automatically |

Never give arivis the `dev` env (Python 3.12, for Zarr tooling only).

**Exporting a pipeline from arivis:** leave **"include entire folder" off**. With it on, the only extra content is the
script folder's `__pycache__` bytecode, which goes stale as soon as the script changes. The script doesn't need any
other files: it imports `gcseg` / `gcseg_arivis` from the pixi env. So on another machine, what matters is
`pixi install` and the interpreter path, not the bundle option.

Details and troubleshooting: [docs/arivis_pixi_setup.md](docs/arivis_pixi_setup.md). Known arivis pitfalls:
[docs/arivis_gotchas.md](docs/arivis_gotchas.md). The run log is written to `%TEMP%\gcseg_arivis.log`.

## Per-sample parameters: GC Studio

Every sample carries its parameters in a sibling YAML next to the data: `data/M434F/M434F.sis` and `data/M434F.tif`
both map to `M434F.gcseg.yaml`. It stores the method, channels, the true full-resolution calibration and only the
values that differ from the method defaults, plus a capped history of edits and runs. Unknown keys and out-of-range
values are rejected, so a typo cannot silently fall back to a default.

```powershell
pixi run gc-studio data/M434F/M434F.sis                         # tune on a live crop preview; values auto-save
pixi run gc-studio data/X.sis --calibration 2.0 4.794 4.794     # set the voxel size (Z Y X, µm) if the file lacks it
```

GC Studio shows the parameters (basic and Advanced) next to an XY slice and a MIP of a crop with the label outlines.
Each change re-runs the crop in the background and is written to the YAML after a short pause, so there is no save
button and nothing to re-enter next time. Opening a sample also registers its fingerprint (shape, dtype, voxel size)
in `%APPDATA%\gcseg\known_data.yaml`; this is how an arivis run finds the YAML without a path, because a running
arivis script cannot see its document's file name. The calibration is scaled to whatever grid arivis sends (e.g. a
50 % Input ROI), so the thresholds in µm stay valid.

## Quick start: command line

```powershell
pixi run gcseg list                                                   # methods and parameters
pixi run gcseg run --input data/M434F.tif --method gc_subtraction     # masks, labels, MIP thumbnails, params JSON
pixi run preview --input data/M434F.tif                               # coarse (bin 4) sanity check
pixi run -e dev to-zarr --input data/M434F.tif                        # optional: sharded OME-Zarr v3 copy
```

Outputs go into the folder named after the input (`data/M434F/`). Input is an ImageJ ZCYX TIFF or the OME-Zarr above.

## Repository layout

```
src/gcseg/                library: no arivis imports, Python >= 3.8
  methods/                one module per segmentation method (gc_subtraction)
  ops.py                  shared primitives, threaded helpers
  runner.py               slab-wise read -> bin -> method -> upsampled labels (used by every front end)
  params.py, registry.py  declarative Param/Role specs, method registry
  io/, viz.py, cli.py     TIFF/Zarr readers, thumbnails, `gcseg` command
src/gcseg_studio/         GC Studio: per-sample YAML, fingerprint registry, crop preview, PyQt dialog
src/gcseg_arivis/         arivis front end (the only code that imports arivis)
  bridge.py               arivis I/O <-> runner (progress, logging)
  generate.py, ui_spec.py generate the Python Segmenter script and .zpipeline from a method's spec
  env.py, live.py, check.py  DLL-path fix, drive a running arivis for tests, environment check
adapters/arivis/          generated scripts/ and pipelines/ (.zpipeline), probes/
tests/                    lib/ (library), adapters_arivis/ (fake and live arivis), fixtures/ (arivis exports)
tools/                    one-off helpers (TIFF -> OME-Zarr)
docs/                     setup, gotchas, adding a method
```

## Development

```powershell
pixi run test             # offline tests (fake arivis API plus the real arivis_parameter module)
pixi run gen-arivis --all # regenerate scripts and bundles after changing a method (tests fail if stale)
pixi run arivis-regress   # live tests against a running arivis (throwaway pipeline, document untouched)
pixi run arivis-params adapters/arivis/scripts/gc_subtraction.py   # which parameters arivis sees
pixi run arivis-inspect data/T1014F/T1014F.sis                      # read-only: pipelines, audit trail, objects (no arivis needed)
pixi run arivis-batch data/T1014F/T1014F.sis data/M434F/M434F.sis  # run the bundle in arivis + ortho projections
```

New methods: [docs/adding_a_method.md](docs/adding_a_method.md). Read
[docs/arivis_gotchas.md](docs/arivis_gotchas.md) before editing the script generator.

| Environment | Python | Purpose |
|---|---|---|
| `default` | 3.8 | library, tests, **arivis External Python Interpreter** |
| `gpu` | 3.8 | `default` + cupy 12 (optional GPU interpreter for arivis) |
| `dev` | 3.12 | Zarr v3 tooling only (never give this one to arivis) |

## Documentation

| Doc | What it covers |
|---|---|
| [docs/arivis_pixi_setup.md](docs/arivis_pixi_setup.md) | Interpreter setup, importing the bundle, scaling, troubleshooting |
| [docs/formats/arivis.md](docs/formats/arivis.md) | arivis document format: .sis header, pipelines + audit trail in .metadata, object store (read-only reader `pixi run arivis-inspect`) |
| [docs/arivis_gotchas.md](docs/arivis_gotchas.md) | Parameter-parser rules, DLL crash, pipe throughput, API facts |
| [docs/adding_a_method.md](docs/adding_a_method.md) | Writing and registering a new method, generating its arivis GUI |
