# Arivis Germinal Centre

3D segmentation of germinal centres (GCs) in cleared, light-sheet-imaged lymphoid tissue: a reusable Python
library (`gcseg`) with thin front ends that all share one runner, one per-sample parameter file and one output format.

```
                         per-sample YAML  (<sample>.gcseg.yaml, edited in GC Studio)
                                   |
   OME-Zarr / TIFF --> headless ---+                                 +--> ortho PNGs (GC channel + outlines)
                                   +--> gcseg runner + method ----> run folder (labels.tif + run.json)
   arivis Pro .sis --> arivis -----+      (pure functions)           +--> rotating volume / surface GIFs
                                                                     +--> arivis objects (arivis front end only)
```

| Front end | Package | Runs on | Use |
|---|---|---|---|
| **headless** | `gcseg_headless` | Linux / Windows, no GUI | batch segmentation from OME-Zarr, QA renderings ([docs/headless.md](docs/headless.md)) |
| **arivis** | `gcseg_arivis` + generated `adapters/arivis/` | Windows + arivis Pro 4.4 | Python Segmenter in an arivis pipeline ([docs/arivis_pixi_setup.md](docs/arivis_pixi_setup.md)) |
| **GC Studio** | `gcseg_studio` | desktop (Qt) | tune a sample's parameters on a live crop preview |
| **CLI** | `gcseg.cli` | anywhere | `gcseg list`, quick full-resolution masks for Fiji |

## How it works

GCs are bright in the GC channel (ch2, green) and absent from the reference channel (ch1, red). Both channels share
the same autofluorescence, scattering and depth shading, so the reference is used as a subtraction mask
(method `gc_subtraction`): tissue mask, local gain-matched subtraction, background removal and local z-score, 3D
hysteresis, then core regrowth and a shape check that keep objects blob-like. The step-by-step method, its
parameters and known limits are in [docs/methods/gc_subtraction.md](docs/methods/gc_subtraction.md).

## Quick start: headless (OME-Zarr)

Requirements: [pixi](https://pixi.sh). On Linux, set `export PIXI_FROZEN=true` first (see
[docs/headless.md](docs/headless.md#linux)).

```bash
pixi run to-zarr --input data/M434F.tif               # once per sample: sharded OME-Zarr -> data/M434F/M434F.ome.zarr
pixi run headless data/M434F/M434F.ome.zarr data/T1014F/T1014F.ome.zarr   # segment + ortho + GIFs, per sample
```

Each sample gives one run folder named by its data id, `runs/<sample>/` (a re-run replaces it), which holds
`labels.tif`, `run.json`, **`results.txt`** (number of GCs, GC volumes, spleen volume, GC volume / spleen volume),
`objects.csv` (volume, position and shape flag per GC), `montage/` (10 x 10 tiles, one GC each), `fiji_image.tif` +
`fiji_labels.tif` + `fiji_roi.zip` (subsampled, calibrated, for Fiji; ROI Manager outlines per GC and slice), `ortho_green.png`, `ortho_labels.png`, `volume.gif` and
`surfaces.gif`; `runs/summary.csv` has one row per sample, and `runs/delivery/<sample>.zip` packs all of it (plus a README) for
collaborators. The steps are also separate tasks: `segment`, `ortho`,
`objects`, `results`, `montage`, `fiji`, `render`, `deliver`. With no run folder given, they use the newest one.

## Quick start: arivis Pro

Requirements: Windows, arivis Pro 4.4, pixi. `pixi install`, then `pixi run arivis-check` prints the interpreter
path to paste into **arivis > Extras > Preferences > Scripting > External Python Interpreter**. Next, import
[`adapters/arivis/pipelines/gc_subtraction.zpipeline`](adapters/arivis/pipelines/gc_subtraction.zpipeline) in the
Analysis panel and run it. Every run also saves a run folder, so the same QA works there:
`pixi run arivis-ortho --raw data/<sample>.tif`. The full setup, interpreter choice (CPU/GPU) and troubleshooting are
in [docs/arivis_pixi_setup.md](docs/arivis_pixi_setup.md). Read [docs/arivis_gotchas.md](docs/arivis_gotchas.md)
before you change the script generator.

> Users never generate arivis scripts. `adapters/arivis/` is committed and kept current with
> `pixi run gen-arivis --all`; tests fail if it is stale. After `git pull`, re-import the `.zpipeline`.

## Per-sample parameters

Each sample has a YAML sibling next to its data: `data/M434F/M434F.sis`, `data/M434F/M434F.ome.zarr` and
`data/M434F.tif` all map to `M434F.gcseg.yaml`. It holds the method, the channels, the true full-resolution
calibration and only the values that differ from the method defaults, plus a capped history of edits and runs
(`source: studio | arivis | headless`). Unknown keys and out-of-range values are rejected.

```bash
pixi run gc-studio data/M434F/M434F.sis                       # tune on a live crop preview; auto-saves
pixi run gc-studio data/X.sis --calibration 2.0 4.794 4.794   # set the voxel size (Z Y X, µm) if the file lacks it
```

An arivis run cannot see its document's path. It finds the YAML by the data's fingerprint (shape, dtype, voxel
size), which GC Studio registers in `%APPDATA%\gcseg\known_data.yaml` (`~/gcseg/` elsewhere).

## Tasks

| Task | Env | What |
|---|---|---|
| `test` / `test-headless` | default / headless | offline tests (py3.8 library + arivis fakes / zarr + rendering) |
| `to-zarr`, `segment`, `ortho`, `render`, `headless` | headless | the headless pipeline ([docs/headless.md](docs/headless.md)) |
| `gc-studio` | default | parameter tuning GUI |
| `gcseg list`, `gcseg run`, `preview` | default | method listing; CLI masks for Fiji |
| `gen-arivis`, `arivis-check`, `arivis-python`, `arivis-params`, `arivis-regress` | default | arivis script generation and live checks |
| `arivis-ortho`, `arivis-inspect`, `arivis-sync` | default | ortho QA of an arivis run; read-only `.sis` inspector; YAML <-> pipeline sync |

| Env | Python | Purpose |
|---|---|---|
| `default` | 3.8 | library, tests, GC Studio, **arivis External Python Interpreter** |
| `gpu` | 3.8 | `default` + cupy 12 (optional GPU interpreter for arivis, Windows) |
| `headless` | 3.12 | OME-Zarr v3, pyvista/VTK rendering. Never give this one to arivis |

## Repository layout

```
src/gcseg/                library: no front-end imports, Python >= 3.8
  methods/                one module per segmentation method (gc_subtraction)
  runner.py               slab-wise read -> bin -> method -> upsampled labels (every front end)
  runs.py                 run folder format (labels.tif + run.json), written by every front end
  render/                 QA from a run folder: grid sampling, ortho PNGs, rotating GIFs (pyvista)
  io/, ops.py, params.py, registry.py, cli.py
src/gcseg_headless/       headless front end: OME-Zarr/TIFF -> run folder -> renderings
src/gcseg_arivis/         arivis front end (the only code that imports arivis): bridge, script generator, live tools
src/gcseg_studio/         GC Studio + per-sample YAML (config.py) + fingerprint registry
adapters/arivis/          GENERATED arivis scripts/ and pipelines/ (.zpipeline), probes/
tests/                    lib/, headless/, adapters_arivis/ (fake and live arivis), studio/, fixtures/
tools/                    TIFF -> OME-Zarr, re-locking pixi without arivis, .sis probe generator
```

New methods: [docs/adding_a_method.md](docs/adding_a_method.md).

## Documentation

| Doc | What it covers |
|---|---|
| [docs/methods/gc_subtraction.md](docs/methods/gc_subtraction.md) | Method `gc_subtraction`: steps, parameters, why, known limits |
| [docs/headless.md](docs/headless.md) | Headless pipeline, outputs, rendering, Linux notes |
| [docs/arivis_pixi_setup.md](docs/arivis_pixi_setup.md) | arivis: interpreter setup, importing the bundle, scaling, troubleshooting |
| [docs/arivis_gotchas.md](docs/arivis_gotchas.md) | arivis parameter-parser rules, DLL crash, pipe throughput, API facts |
| [docs/formats/arivis.md](docs/formats/arivis.md) | arivis document format (read-only reader `pixi run arivis-inspect`) |
| [docs/adding_a_method.md](docs/adding_a_method.md) | Writing and registering a new method, generating its arivis GUI |
