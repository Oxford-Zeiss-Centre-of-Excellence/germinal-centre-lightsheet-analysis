# Arivis Germinal Centre

3D segmentation of germinal centres (GCs) in cleared, light-sheet-imaged lymphoid tissue: a reusable Python
library (`gcseg`) with thin front ends that all share one runner, one per-sample parameter file and one output format.

```
                         per-sample YAML  (<sample>.gcseg.yaml, edited in GC Studio)
                                   |
   OME-Zarr / TIFF --> headless ---+                                 +--> ortho PNGs (GC channel + outlines)
                                   +--> gcseg runner + method ----> run folder (labels.tif + run.json)
   crop preview  --> GC Studio ----+      (pure functions)           +--> results, objects.csv, montage, Fiji, GIFs
                                                                     +--> delivery zip + summary.csv
```

| Front end | Package | Runs on | Use |
|---|---|---|---|
| **headless** | `gcseg_headless` | Linux / Windows, no GUI | batch segmentation from OME-Zarr, QA renderings ([docs/headless.md](docs/headless.md)) |
| **GC Studio** | `gcseg_studio` | desktop (Qt) | tune a sample's parameters on a live crop preview |
| **CLI** | `gcseg.cli` | anywhere | `gcseg list`, quick full-resolution masks for Fiji |

The arivis Pro 4.4 front end was retired in November 2026: see [archive/arivis/](archive/arivis/README.md); its last
working state is the tag `arivis-final`.

## How it works

GCs are bright in the GC channel (ch2, green) and absent from the reference channel (ch1, red). Both channels share
the same autofluorescence, scattering and depth shading, so the reference is used as a subtraction mask
(method `gc_subtraction`): tissue mask, local gain-matched subtraction, background removal and local z-score, 3D
hysteresis, then core regrowth and a shape check that keep objects blob-like. The step-by-step method, its
parameters and known limits are in [docs/methods/gc_subtraction.md](docs/methods/gc_subtraction.md).

## Quick start: headless (OME-Zarr)

Requirements: [pixi](https://pixi.sh). On Linux, `export PIXI_FROZEN=true` keeps runs on the committed lock.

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

**Routine batches** (a collaborator's whole dataset): one manifest per project in `projects/`, run on kirpc602 with
`pixi run -e headless batch projects/<project>.yaml` (resumable; per-sample status; `--publish` copies the zips to the
collaborator's share). From the workstation: `tools/kirpc batch|status|log|qc <project>`; `tools/kirpc qc <project>`
opens `qc.html`, one QC page over all samples against a reference batch. See [docs/runbook.md](docs/runbook.md).

## Per-sample parameters

Each sample has a YAML sibling next to its data: `data/M434F/M434F.ome.zarr`, `data/M434F/M434F.sis` and
`data/M434F.tif` all map to `M434F.gcseg.yaml`. It holds the method, the channels, the true full-resolution
calibration and only the values that differ from the method defaults, plus a capped history of edits and runs
(`source: studio | headless | cli`; older entries also `arivis`). Unknown keys and out-of-range values are rejected.

```bash
pixi run gc-studio data/M434F/M434F.ome.zarr                 # tune on a live crop preview; auto-saves
pixi run gc-studio data/X.tif --calibration 2.0 4.794 4.794   # set the voxel size (Z Y X, µm) if the file lacks it
```

## Tasks

| Task | Env | What |
|---|---|---|
| `test` / `test-headless` | default (any) | all offline tests / library + headless only |
| `to-zarr`, `segment`, `ortho`, `render`, `headless` | default or headless | the headless pipeline ([docs/headless.md](docs/headless.md)) |
| `gc-studio` | default | parameter tuning GUI |
| `gcseg list`, `gcseg run`, `preview` | default | method listing; CLI masks for Fiji |
| `sis-inspect` | default | read-only inspector for legacy arivis `.sis` documents |

| Env | Python | Purpose |
|---|---|---|
| `default` | 3.12 | library, tests, GC Studio, headless pipeline (OME-Zarr v3, pyvista/VTK) |
| `headless` | 3.12 | `default` without Qt/GC Studio, for servers; same solve group, so same versions |
| `gpu` | 3.12 | `default` + cupy 13 (optional) |
| `docs` | 3.12 | mkdocs-material: `docs-serve`, `docs-build` |

## Repository layout

```
src/gcseg/                library: no front-end imports, Python >= 3.12
  methods/                one module per segmentation method (gc_subtraction)
  runner.py               slab-wise read -> bin -> method -> upsampled labels (every front end)
  runs.py                 run folder format (labels.tif + run.json), written by every front end
  render/                 QA from a run folder: grid sampling, ortho PNGs, rotating GIFs (pyvista)
  io/                     TIFF / OME-Zarr stacks; read-only legacy arivis .sis reader (sis.py, arivis_doc.py)
  ops.py, params.py, registry.py, cli.py
src/gcseg_headless/       headless front end: OME-Zarr/TIFF -> run folder -> renderings
src/gcseg_studio/         GC Studio + per-sample YAML (config.py)
tests/                    lib/, headless/, studio/, fixtures/
tools/                    TIFF -> OME-Zarr, .sis probe generator
archive/arivis/           retired arivis Pro front end (reference only; tag arivis-final)
```

New methods: [docs/adding_a_method.md](docs/adding_a_method.md).

## Documentation

The docs are an MkDocs (Material) site built from `docs/`: `pixi run -e docs docs-serve` (live preview) or
`pixi run -e docs docs-build` (strict, into `site/`). Start with the runbook and the dataset log.

| Doc | What it covers |
|---|---|
| [docs/index.md](docs/index.md) | Overview, architecture, status |
| [docs/runbook.md](docs/runbook.md) | Routine batch for a new dataset: manifest, QA, batch, delivery |
| [docs/datasets.md](docs/datasets.md) | Datasets & deliveries log (TT26, MT26) |
| [docs/outputs.md](docs/outputs.md) | Run folder and delivery zip contents |
| [docs/roadmap.md](docs/roadmap.md) | Open items; planned method/preset marketplace |
| [docs/methods/gc_subtraction.md](docs/methods/gc_subtraction.md) | Method `gc_subtraction`: steps, parameters, why, known limits |
| [docs/headless.md](docs/headless.md) | Headless pipeline, outputs, rendering, Linux notes |
| [docs/formats/arivis.md](docs/formats/arivis.md) | legacy arivis document format (read-only reader `pixi run sis-inspect`) |
| [docs/adding_a_method.md](docs/adding_a_method.md) | Writing and registering a new method |
| [archive/arivis/](archive/arivis/README.md) | retired arivis Pro front end: what it was, status, how to resurrect |
