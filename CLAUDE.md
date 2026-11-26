# Notes for AI assistants / new contributors

Project: `gcseg` - reusable 3D segmentation methods for light-sheet volumes (germinal centres), plus thin front ends:
headless (`gcseg_headless`, OME-Zarr, Linux/Windows; the production route), GC Studio (per-sample YAML editor), CLI.
All share the runner, the per-sample YAML and the run-folder format (`gcseg.runs`). See `README.md` and the MkDocs
site (`pixi run -e docs docs-serve`).

The arivis Pro 4.4 front end is retired: code/docs/tests in `archive/arivis/` (not on the path, not tested), last live
state at the tag `arivis-final`; its frozen Python 3.8 env is `archive/arivis/env/`. Do not revive it unless asked.

## Ground rules
- `src/gcseg/` must never import a front end; methods are pure functions registered in `src/gcseg/methods/`.
- Python 3.12 in every env (`default` = library + GC Studio + headless; `headless` = same minus Qt, for servers).
- QA renderers (`gcseg.render`) read only run folders; never add a renderer that is specific to one front end.
- `gcseg.io.sis` / `gcseg.io.arivis_doc` read legacy arivis `.sis` documents from disk, read-only. Never write to them.
- Linux: `export PIXI_FROZEN=true` for normal runs; re-lock deliberately with plain `pixi lock`.
- Data (`data/`, `*.tif`, `*.zarr`, `*.zip`) is gitignored; never commit it. No license chosen yet (TODO in `pyproject.toml`).

## Commands
- `pixi run test` - all offline tests; `pixi run test-headless` - lib + headless only (also `-e headless`).
- `pixi run headless data/<s>/<s>.ome.zarr ...` - segment + ortho + results.txt + objects.csv + montage/ + Fiji TIFFs +
  GIFs into `runs/<s>/` (one folder per data id, replaced on re-run; `runs/summary.csv` across samples) and the
  collaborator zip `runs/delivery/<s>.zip` (`pixi run deliver [runs...]`);
  single steps: `segment`, `ortho [run]`, `render [run]`; `to-zarr --input data/X.tif` first. See `docs/headless.md`.
- `pixi run gc-studio <data>` - tune a sample's parameters on a crop preview; auto-saves `<sample>.gcseg.yaml`.
- `pixi run sis-inspect <doc.sis> [--json|--extract P OUT|--objects]` - read-only legacy arivis document reader.
- `pixi run gcseg run --input data/X.tif --method gc_subtraction` (CLI full-res masks).
- `pixi run -e docs docs-build` (strict) / `docs-serve` - MkDocs site from `docs/` (`mkdocs.yml`).

## Current status / next
Parameters are per sample in `<sample>.gcseg.yaml` (sibling of the data; `src/gcseg_studio/config.py`), edited in GC
Studio with auto-save; every run appends a `run` history entry. Do NOT run parameter searches unprompted; the user
tunes in the Studio. Routine batches, dataset log and open items: `docs/runbook.md`, `docs/datasets.md`,
`docs/roadmap.md`.
