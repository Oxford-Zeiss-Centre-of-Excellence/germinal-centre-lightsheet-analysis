# arivis Pro front end (archived)

From October to November 2026 `gcseg` also ran inside **arivis Pro 4.4** as a Python Segmenter operation in an
arivis analysis pipeline (Windows, the pixi `default` env as arivis's External Python Interpreter, Python 3.8;
that frozen env is kept in `archive/arivis/env/`, the main tree is now Python 3.12).
It was retired in November 2026 in favour of the headless OME-Zarr pipeline on Linux.

- Code, docs and tests: `archive/arivis/` in the repository (with its own README: file map, status, how to revive).
- Last working state: annotated tag **`arivis-final`** (commit 122ecf5). `git checkout arivis-final`, then on Windows
  with arivis installed `pixi install` and `pixi run arivis-check`.
- Still live: the read-only `.sis` reader (`gcseg.io.sis`) and document inspector (`pixi run sis-inspect`), so GC
  Studio and scripts can read legacy arivis documents. Format notes: [Legacy arivis document format](formats/arivis.md).

## What worked

- Parameters shown in the arivis GUI with human-facing names and bracketed hints, generated from the method's
  `Param` metadata (`gen-arivis`), and distributed as a `.zpipeline` bundle with `Parameters` pre-filled.
- Input ROI scaling 0.5 as the default analysis grid; the headless pipeline's OME-Zarr level 1 reproduces it
  (M434F 476 vs 489 objects, T1014F 588 vs 609).
- Per-sample YAML loaded inside arivis runs (explicit config file, or a data-fingerprint registry) with a `run`
  history entry; GC Studio could be opened from the arivis node.
- A reverse-engineered, bit-exact `.sis` pixel reader and a read-only document/pipeline inspector.

## Why it was retired

- **Throughput.** The arivis IPC pipe moved about **100 MB/s**; reading one spleen took minutes, while the actual
  compute was not the bottleneck (CPU vs GPU made little difference). Reading the same data from OME-Zarr takes
  10-15 s.
- **No reliable automation.** Importing or running pipelines through the arivis API could crash arivis, so every run
  was a manual GUI step; no unattended batch.
- **Platform.** Windows-only wheel as a local path dependency made the pixi lock awkward on Linux.

## Gotchas worth remembering

- **Silent parameter loss.** arivis shows *no parameters at all* if `main()` has default values, if
  `param_range` is imported under an alias, or if the decorator layout differs from what its parser expects.
  No error is shown.
- **DLL crash 0xC06D007F.** The script crashed on import unless the env's DLL folder was put on `PATH` first; the
  same error appeared in GC Studio when PyQt5 was imported before the numeric stack (import numpy / scipy /
  scikit-image first).
- **Scaled Input ROI** runs create `<name>-Input ROI (n).sis` copies; whether objects from a scaled input land in
  full-resolution space was never confirmed.
- **The IPC connection is not thread-safe**: reads had to be serial.

The full list (parameter-parser rules, pipe measurements, API facts, Qt pitfalls) is
`archive/arivis/docs/arivis_gotchas.md`.
