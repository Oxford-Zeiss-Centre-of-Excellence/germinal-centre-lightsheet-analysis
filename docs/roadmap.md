# Roadmap

## Now

- **MT26 X-31 flu** (headless only for this delivery): parameter comparison (`sweep`) on 3 spleens, the user picks
  `seed` / `min_vol_um3`, then `tools/kirpc batch MT26_flu --force --publish` writes per-sample folders to RFS
  ([datasets](datasets.md#mt26-x-31-flu-tato-vs-mfat), [runbook](runbook.md)).
- Done: manifest batch (convert, segment, QA with XY slices + GIFs, deliver, publish as folders or zips),
  `tools/kirpc` shortcuts, `sweep`, arivis archived, Python 3.12.

## Open items

1. **Group-level summary.** `summary.csv` has the manifest `group`; still to do: a per-group table (GC count,
   GC/spleen %) in the delivery, so TATO vs MFAT comparisons need no spreadsheet work.
2. **Web GC Studio** (planned, below) to replace the PyQt Studio on headless servers.
3. **Mesh export** of GC surfaces (e.g. per-object `.ply`/`.obj` or one `.vtp`) for 3D figures.
4. **Fiji plugin / Fiji-side QA**: today Fiji gets subsampled TIFFs + ROI zips; a plugin could open a delivery
   folder in one step.
5. **CI**: run `pixi run test` and `test-headless` on push; add `docs-build` so the site stays strict-clean.
6. **Methods.** A second method (e.g. a trained CNN on kirpc602's GPUs, using the delivered labels as a starting
   point for annotation) would exercise the registry and the marketplace below.
7. **License**: still a TODO in `pyproject.toml`; needed before any public catalogue.

## Web GC Studio (planned, not started)

Decided 27 Nov 2026: deliveries stay headless (sweep + pick from slices); the Studio moves to the browser later.

- **Why**: the PyQt Studio needs a display on the server; data (OME-Zarr, ~20 GB per spleen) lives on kirpc602.
- **Shape**: a small Python backend on kirpc602 (`gcseg_web`, e.g. FastAPI) serving crops of the OME-Zarr at any
  level, preview segmentations of a crop with given parameters (`runner.segment_binned` on the crop), the per-sample
  YAML (`gcseg_studio.config.SampleConfig`: load, validate, auto-save, history) and the run folders' QA images; a JS
  front end (Vite, hot reload) with crop/plane viewer, outline overlay, parameter panel from the method's `Param`
  metadata (names, units, ranges) and a side-by-side view of sweep settings. Access: `ssh -L 8000:localhost:8000
  kirpc602`, nothing large leaves the server.
- **Not Tauri for now**: a desktop shell adds a Rust toolchain and per-OS packaging and still has to fetch data from
  the server; it can wrap the same front end later if a desktop app is wanted.
- **PyQt Studio**: archive next to `archive/arivis/` as the reference once the web Studio covers it; its YAML logic
  stays in the library and is reused.
- **Shared with the marketplace below**: the same JS front-end stack and the method/`Param` metadata export.

## Method/plugin marketplace (planned, JS)

Goal: a static, searchable catalogue of what `gcseg` can do, so collaborators and other facility users can see the
available methods, what each parameter means, what the output looks like, and how to install a method or a ready
preset. Plan only; no code yet.

### Data: `marketplace/index.json`

A Python exporter (`pixi run gcseg export-catalogue`, in `gcseg.cli`) walks the method registry and writes one JSON
file. Everything comes from metadata that already exists, plus two small additions (`version`, example images):

```json
{
  "generated": "2026-12-01T10:00:00Z",
  "gcseg_version": "0.1.0",
  "methods": [
    {
      "name": "gc_subtraction",
      "title": "GC subtraction",
      "summary": "GC channel minus locally gain-matched reference channel, ...",
      "version": "1.0.0",
      "doc": "methods/gc_subtraction/",
      "roles": [{"name": "gc", "description": "...", "default_channel": 2},
                {"name": "ref", "description": "...", "default_channel": 1}],
      "params": [{"name": "seed", "label": "Seed threshold", "default": 5.0, "min": 0.0, "max": 10.0,
                  "unit": "fraction", "advanced": false, "description": "..."}],
      "examples": [{"image": "img/gc_subtraction/ortho_labels_M434F.png", "caption": "M434F, level 1"}]
    }
  ],
  "presets": [
    {"name": "tt26_default", "method": "gc_subtraction", "params": {}, "channels": {"gc": 2, "ref": 1},
     "description": "Parameters used for the TT26 delivery", "file": "presets/tt26_default.gcseg.yaml"}
  ]
}
```

- Methods: from `gcseg.registry` (`name`, `title`, `summary`, `roles`, `params`); `Param` already carries label,
  default, min/max, unit, `advanced` and description. Add a `version` class attribute to `Method` (bumped when the
  output can change), and an optional `examples` list pointing at ortho / montage PNGs from a reference run.
- Presets: per-sample YAML files stripped of `data`/`history` (`method`, `channels`, `params`, `framework`),
  stored under `marketplace/presets/`. They are the "installable pipelines" for now: a method plus tuned values.
- The exporter validates every preset against its method (`Method.validate`), so the catalogue never lists a preset
  that would be rejected at run time. A test compares the committed `index.json` with a fresh export (as the old
  arivis script generator test did) so it cannot go stale.

### Front end

- Static files only: `marketplace/index.html`, one small ES module (`app.js`) and a stylesheet; no build step
  (or Vite only if it grows). It fetches `index.json`, renders method cards (title, summary, version, example
  image), a detail view with the parameter table (label, default, range, unit, description; advanced ones folded)
  and roles, and client-side search over name / summary / parameter text.
- Hosting: published next to this MkDocs site (copied into `site/marketplace/` by `docs-build`, linked from the
  nav), or any static host. Works offline from a file share.

### Install

- **Preset**: copy the preset YAML next to the data as `<sample>.gcseg.yaml` (the catalogue shows the exact
  command), or `pixi run gcseg install <preset> --data <path>` which does the copy and fills `data`.
- **Method** from another repository (later): `pixi run gcseg install <name>` resolves an entry with a `package`
  field (git URL or wheel) and `pip install`s it into the env; methods register through a Python entry point group
  (`gcseg.methods`), so `gcseg.registry` picks them up without code changes here. Until there is a second method
  source, keep methods in `src/gcseg/methods/` and use presets only.

### Steps

1. `Method.version` + exporter + staleness test (Python only).
2. Presets folder with the TT26 / MT26 parameters.
3. Static JS page and docs-build hook.
4. Entry-point plugin loading and `gcseg install` for external methods.
