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
(method `gc_subtraction`):

1. **Tissue mask**: Otsu threshold on the log of both channels, largest component, holes filled.
2. **Channel normalisation**: subtract each channel's background, then fit a *local* gain `k = G(gc) / G(ref)` over
   reference-bright tissue (Gaussian, about 60 µm).
3. **Excess fraction**: `(gc - k·ref) / local GC level`: about 0 in tissue and follicles, high in GCs.
4. **Masked local background removal** (`Background sigma`, 100 µm; `Background peak cap`, 0.3): subtracts the excess
   fraction's own local mean over tissue that is *not* likely GC, in two passes. A broad diffuse ch2 glow (e.g. the
   central cavity of T1014F) cancels; a compact GC is excluded from the average and keeps its height. 0 turns it off.
5. **Local contrast** (`Local contrast sigma`, 150 µm): divides by the local robust spread (a local z-score). 0 = off.
6. **3D hysteresis**: seed 5, grow 2 (z units; about 0.5 / 0.3 with local contrast off), inside the tissue minus a
   30 µm rim, then minimum/maximum volume, hole filling and labelling. A mismatch between mode and thresholds is refused.

Known limits: a glow with an abrupt edge can leave thin rim objects along that edge; faint GCs in dark follicles may
need a slightly lower seed. All thresholds are unitless or in µm and the voxel size is taken from the data, so results
do not depend on the analysis grid. Heavy steps are multi-threaded and match the serial code exactly.

## Quick start: headless (OME-Zarr)

Requirements: [pixi](https://pixi.sh). On Linux, set `export PIXI_FROZEN=true` first (see
[docs/headless.md](docs/headless.md#linux)).

```bash
pixi run to-zarr --input data/M434F.tif               # once per sample: sharded OME-Zarr -> data/M434F/M434F.ome.zarr
pixi run headless data/M434F/M434F.ome.zarr data/T1014F/T1014F.ome.zarr   # segment + ortho + GIFs, per sample
```

Each sample gives one run folder, `runs/<time>_gc_subtraction_<sample>/`, which holds `labels.tif`, `run.json`,
`ortho_green.png`, `ortho_labels.png`, `volume.gif` and `surfaces.gif`. The steps are also separate tasks: `segment`,
`ortho`, `render`. With no run folder given, `ortho` and `render` use the newest one.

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
| [docs/headless.md](docs/headless.md) | Headless pipeline, outputs, rendering, Linux notes |
| [docs/arivis_pixi_setup.md](docs/arivis_pixi_setup.md) | arivis: interpreter setup, importing the bundle, scaling, troubleshooting |
| [docs/arivis_gotchas.md](docs/arivis_gotchas.md) | arivis parameter-parser rules, DLL crash, pipe throughput, API facts |
| [docs/formats/arivis.md](docs/formats/arivis.md) | arivis document format (read-only reader `pixi run arivis-inspect`) |
| [docs/adding_a_method.md](docs/adding_a_method.md) | Writing and registering a new method, generating its arivis GUI |
