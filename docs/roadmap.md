# Roadmap

## Now

- **Manifest-driven batch** (`pixi run -e headless batch projects/<PROJECT>.yaml`): slice-folder conversion,
  segment, render, deliver and copy to RFS in one command ([runbook](runbook.md)). Being implemented.
- **MT26 X-31 flu**: process and deliver the 10 spleens ([datasets](datasets.md#mt26-x-31-flu-tato-vs-mfat)).

## Open items

1. **Group-level summary.** Carry the manifest `group` into `summary.csv` and add a per-group table (GC count,
   GC/spleen %) to the delivery, so TATO vs MFAT style comparisons need no spreadsheet work.
2. **Finer voxel sizes.** MT26 is 3.776 µm in XY vs 4.794 µm for TT26: confirm the µm-based parameters and the
   level-1 grid give comparable objects; document any per-dataset parameter change in the dataset log.
3. **Mesh export** of GC surfaces (e.g. per-object `.ply`/`.obj` or one `.vtp`) for 3D figures.
4. **Fiji plugin / Fiji-side QA**: today Fiji gets subsampled TIFFs + ROI zips; a plugin could open a delivery
   folder in one step.
5. **CI**: run `pixi run test` and `test-headless` on push; add `docs-build` so the site stays strict-clean.
6. **Python floor.** The `default` env is still Python 3.8 only because arivis needed it. Moving it (and GC Studio)
   to 3.12 would allow one env for everything; the library's 3.8 compatibility rule could then go.
7. **Methods.** A second method (e.g. a trained CNN on kirpc602's GPUs, using the delivered labels as a starting
   point for annotation) would exercise the registry and the marketplace below.
8. **License**: still a TODO in `pyproject.toml`; needed before any public catalogue.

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
