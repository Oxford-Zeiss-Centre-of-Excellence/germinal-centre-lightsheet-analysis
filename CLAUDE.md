# Notes for AI assistants / new contributors

Project: `gcseg` - reusable 3D segmentation methods for light-sheet volumes (germinal centres), plus thin front-ends:
a CLI and an arivis Pro 4.4 adapter. See `README.md` for the architecture.

## Ground rules
- `src/gcseg/` must never import arivis or any front-end; methods are pure functions registered in `src/gcseg/methods/`.
- arivis code lives only in `src/gcseg_arivis/`; the arivis scripts in `adapters/arivis/scripts/` are GENERATED
  (`pixi run gen-arivis --all`) - never hand-edit them; tests fail if they are stale.
- Library code stays Python 3.8 compatible (arivis external interpreter). The `dev` env (3.12) is only for Zarr tooling.
- Data (`data/`, `*.tif`, `*.zarr`, `*.zip`) is gitignored; never commit it. No license chosen yet (TODO in `pyproject.toml`).

## READ FIRST before touching arivis scripts: `docs/arivis_gotchas.md`
arivis silently shows **no parameters** if `main()` has defaults, `param_range` is aliased, or the decorator layout is
wrong; and the script crashes with 0xC06D007F unless the env's DLL folder is put on PATH first. Both are tested.
Do not "tidy" the generated script template without running `pixi run test` AND `pixi run arivis-regress`.

## Commands
- `pixi run test` - all offline tests (fake arivis API, real `arivis_parameter`).
- `pixi run arivis-regress` / `pixi run arivis-params <script.py>` - need arivis RUNNING with a document open; use a
  throw-away pipeline and leave the document unchanged.
- `pixi run arivis-ortho --raw data/<sample>.tif [runs/<run>]` - QA projections from the labels each arivis run saves
  to `runs/` (bridge.save_run). Run pipelines in the arivis GUI; API-driven import/run can crash arivis (gotchas 12).
- `pixi run arivis-inspect <doc.sis> [--json|--extract P OUT|--objects]` - READ-ONLY document reader (pipelines are XML
  rows in `.metadata`; see `docs/formats/arivis.md`). Never write to arivis document files.
- `pixi run arivis-check` - env sanity + arivis session reachable; prints the interpreter path for arivis Preferences.
- `pixi run gcseg run --input data/X.tif --method gc_subtraction` (CLI), `pixi run -e dev to-zarr --input ...` (sharded OME-Zarr).

## Current status / next
Verified live in arivis: parameters show up, human-facing names + bracket hints, zpipeline-only distribution with
`Parameters` pre-filled (format taken from `tests/fixtures/*_exported_by_arivis.zpipeline`), Input ROI scaling 0.5 default.
Key performance fact: the arivis IPC pipe (~100 MB/s) dominates, not CPU/GPU - see `docs/arivis_gotchas.md` section 8.
Parameters are per sample in `<sample>.gcseg.yaml` (sibling of the data; `src/gcseg_studio/config.py`), edited in GC Studio
(`pixi run gc-studio <data>`) with auto-save; arivis runs load it (Config_file or registry fingerprint) and append a
`run` history entry. Do NOT run parameter searches unprompted; the user tunes in the Studio.
Open: (1) arivis-side `Open_GC_Studio` flow live test; (2) node-side subsampling via `ctx.get_scaled_input`;
(3) zarr->sis writer + CI, then a Fiji plugin; (4) mesh export; (5) confirm objects from a SCALED Input ROI land in
full-resolution space. Qt pitfalls: `docs/arivis_gotchas.md` sections 15-16. The ZEISS Cellpose reference script is local, not in git.
