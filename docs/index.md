# gcseg

`gcseg` segments **germinal centres (GCs) in 3D** in cleared, light-sheet-imaged spleens and reports what
collaborators ask for: **GC count, the volume of each GC, and total GC volume relative to spleen volume**. It is a
reusable Python library with thin front ends that share one runner, one per-sample parameter file and one output
format.

This site is the maintenance hub: how to run a routine batch, what was delivered to whom, what the outputs mean, how
the method works, and what is next.

## Architecture

```
                     per-sample YAML  (<sample>.gcseg.yaml, next to the data; edited in GC Studio)
                               |
OME-Zarr / TIFF --> headless --+                                +--> results.txt / objects.csv / summary.csv
                               +--> gcseg runner + method ---> run folder (labels.tif + run.json)
crop preview --> GC Studio ----+     (pure functions)           +--> ortho, montage, Fiji TIFFs + ROIs, 3D GIFs
                                                                +--> delivery zip per sample
```

| Part | Package | Runs on | Use |
|---|---|---|---|
| **library** | `gcseg` | Python >= 3.12 | methods (`gcseg.methods`), slab-wise runner, run-folder format (`gcseg.runs`), QA renderers (`gcseg.render`), delivery zips (`gcseg.deliver`) |
| **headless** | `gcseg_headless` | Linux / Windows, no GUI (`default` or `headless` env, Python 3.12) | **production route**: OME-Zarr in, run folder + renderings + delivery out ([Headless pipeline](headless.md)) |
| **GC Studio** | `gcseg_studio` | desktop, PyQt5 (`default` env) | tune one sample's parameters on a live crop preview; auto-saves `<sample>.gcseg.yaml` |
| **CLI** | `gcseg.cli` | anywhere | `pixi run gcseg list`, quick full-resolution masks for Fiji |

Rules that keep this working: methods are pure functions registered in `src/gcseg/methods/` and never import a
front end; renderers read only run folders; every front end writes the same run folder, so QA and delivery are
shared.

## Method in one paragraph

GCs are bright in the GC channel (568 nm, tdTomato) and absent from the reference channel (488 nm). Both channels
share autofluorescence, scattering and depth shading, so `gc_subtraction` builds a tissue mask, subtracts the locally
gain-matched reference, normalises to a local z-score, runs 3D hysteresis, then regrows cores and checks shape so
objects stay blob-like. Details and limits: [gc_subtraction](methods/gc_subtraction.md).

## Status (November 2026)

- **Production:** headless pipeline on Linux (`kirpc602`), OME-Zarr level 1 analysis grid (2x binned). Delivered the
  TT26 batch (7 spleens). MT26 X-31 flu (10 spleens) is being processed. See [Datasets & deliveries](datasets.md).
- **Parameters:** per sample in `<sample>.gcseg.yaml`, tuned by hand in GC Studio; no automatic parameter search.
- **arivis Pro front end:** retired; code in `archive/arivis/`, last working state at tag `arivis-final`
  ([Archive](archive.md)). Legacy `.sis` documents can still be read (`pixi run sis-inspect`, GC Studio).
- **Next:** [Roadmap](roadmap.md).

## Quick commands

```bash
export PIXI_FROZEN=true                                  # Linux: use the committed lock
pixi run test && pixi run test-headless                  # offline tests
pixi run to-zarr --input data/M434F.tif                  # TIFF -> OME-Zarr (once per sample)
pixi run headless data/M434F/M434F.ome.zarr              # segment + all QA + results
pixi run deliver runs/M434F                              # collaborator zip
pixi run gc-studio data/M434F/M434F.ome.zarr             # tune parameters
pixi run -e docs docs-serve                              # this site, live at http://127.0.0.1:8000
```
