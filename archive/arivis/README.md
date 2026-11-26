# Archived: arivis Pro 4.4 front end

**Retired in November 2026.** The headless OME-Zarr pipeline (`gcseg_headless`, Linux) is now the production route;
GC Studio and the `gcseg` library stay. This folder keeps the arivis code, docs and tests for reference only. It is
not on the Python path, not in any pixi env and not run by `pixi run test`; imports inside it point at the old
locations and will not resolve from here.

## What it was

`gcseg` methods ran inside an arivis Pro 4.4 analysis pipeline as a **Python Segmenter** operation (Windows, arivis's
External Python Interpreter set to the pixi `default` env, Python 3.8):

| Path here | Was | Role |
|---|---|---|
| `src/gcseg_arivis/` | `src/gcseg_arivis/` | bridge (arivis reads -> `gcseg.runner` -> arivis objects + run folder), script generator, live parameter check, YAML <-> pipeline sync, env check |
| `src/gcseg_studio/registry.py` | `src/gcseg_studio/registry.py` | data-fingerprint registry so an arivis run (which cannot see its document path) found its `<sample>.gcseg.yaml` |
| `adapters/arivis/scripts/` | `adapters/arivis/scripts/` | GENERATED Python Segmenter scripts (`pixi run gen-arivis --all`) |
| `adapters/arivis/pipelines/` | same | `.zpipeline` bundles with `Parameters` pre-filled, imported in the arivis Analysis panel |
| `adapters/arivis/probes/` | same | parameter-parser and Qt probes used to reverse-engineer arivis behaviour |
| `docs/arivis_gotchas.md` | `docs/` | **read first**: parameter-parser rules, DLL crash, IPC pipe throughput, API facts |
| `docs/arivis_pixi_setup.md` | `docs/` | interpreter setup, importing the bundle, Input ROI scaling, troubleshooting |
| `tests/adapters_arivis/` | `tests/adapters_arivis/` | fake-API adapter tests, sync tests, live regression (`pixi run arivis-regress`) |
| `tests/fixtures/*.zpipeline` | `tests/fixtures/` | pipelines exported by arivis (the `.zpipeline` format reference) |

Kept in the live tree because they read files on disk without arivis: the `.sis` pixel reader
(`src/gcseg/io/sis.py`, was `gcseg_arivis/sis.py`), the read-only document inspector (`src/gcseg/io/arivis_doc.py`,
was `gcseg_arivis/doc.py`, task `pixi run sis-inspect`), their tests (`tests/lib/test_sis_reader.py`,
`test_doc_reader.py`), the probe fixtures, `tools/make_sis_probes.py` and `docs/formats/arivis.md`. GC Studio still
opens `.sis` files through that reader. `tools/lock_without_arivis.py` (re-locking pixi on Linux around the
Windows-only arivis wheel) was deleted: the wheel is no longer a dependency.

## Status at archive time

Verified live in arivis: parameters show up, human-facing names + bracket hints, zpipeline-only distribution with
`Parameters` pre-filled (format taken from `tests/fixtures/*_exported_by_arivis.zpipeline`), Input ROI scaling 0.5
default. Key performance fact: the arivis IPC pipe (~100 MB/s) dominates, not CPU/GPU (`docs/arivis_gotchas.md`
section 8). arivis runs loaded the per-sample YAML (Config_file or registry fingerprint) and appended a `run` history
entry. Pipelines were run in the arivis GUI; API-driven import/run could crash arivis (gotchas 12), hence no arivis
batch runner.

Open when retired: (1) arivis-side `Open_GC_Studio` flow live test; (2) node-side subsampling via
`ctx.get_scaled_input`; (3) zarr->sis writer + CI, then a Fiji plugin; (4) mesh export; (5) confirm objects from a
SCALED Input ROI land in full-resolution space. Qt pitfalls: `docs/arivis_gotchas.md` sections 15-16.

## Environment

`env/pixi.toml` and `env/pixi.lock` are the manifest and lock file from `arivis-final`, unchanged: the frozen
Python 3.8 env (numpy 1.24, scipy 1.10, scikit-image 0.21, PyQt5, cupy 12, plus the Windows-only arivis wheel)
that arivis Pro 4.4's External Python Interpreter needs. The main tree has since moved to Python 3.12.

The archived code runs against the library **as of the tag**, not the current `src/gcseg/`; it is not meant to (and
will not) import the current library. To use it, check the tag out in its own worktree, where the same manifest and
lock are at the root, and follow the docs there (`docs/arivis_pixi_setup.md`):

```bash
git worktree add ../gcseg-arivis arivis-final
cd ../gcseg-arivis && pixi install   # Windows with arivis Pro 4.4 installed
```

## Resurrect

Everything worked at the annotated tag `arivis-final` (commit 122ecf5):

```bash
git checkout arivis-final            # or: git switch -c arivis-revival arivis-final
pixi install                         # on Windows with arivis Pro 4.4 installed (the wheel is a local path dependency)
pixi run arivis-check                # prints the interpreter path for arivis Preferences
pixi run test && pixi run arivis-regress
```

To port it forward instead, move `src/gcseg_arivis`, `adapters/` and `tests/adapters_arivis` back, re-point the
imports `gcseg_arivis.sis` / `gcseg_arivis.doc` to `gcseg.io.sis` / `gcseg.io.arivis_doc`, restore the Windows-only
`arivis-vision4d` wheel and `pywin32` in `pixi.toml`, and run both test suites.
