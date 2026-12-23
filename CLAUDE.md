# Notes for AI assistants and contributors

`gcseg` segments germinal centres in 3D in light-sheet images. One library, three thin front ends: headless pipeline
(`gcseg_headless`, the production route), GC Studio (`gcseg_studio`, settings editor) and a CLI (`gcseg.cli`). They share
the runner, the per-sample YAML (`<sample>.gcseg.yaml`) and the run-folder format (`gcseg.runs`).

## Ground rules
- `src/gcseg/` must never import a front end; methods are pure functions registered in `src/gcseg/methods/`.
- QA renderers (`gcseg.render`) read only run folders and the raw data they point to.
- Do not change method defaults or output without saying so: published results depend on them (`docs/reproduce-paper.md`).
- Do not run parameter searches unprompted; the user tunes in GC Studio or asks for a `sweep`.
- Images, runs, `internal/`, `manuscript/` and all `projects/*.yaml` except `example.yaml` are gitignored. Never commit
  them, and keep sample ids, server paths and collaborator names out of tracked files.
- `export PIXI_FROZEN=true` for normal runs; re-lock deliberately with `pixi lock`.

## Commands
- `pixi run test` (all tests), `pixi run test-headless` (without Qt).
- `pixi run batch projects/<project>.yaml` (pipeline), `pixi run gc-studio <image>` (settings).
- `pixi run -e docs docs-build` (strict) / `docs-serve`.

## Documentation
Written in layers: `README.md` (5-minute read, no internals) -> `docs/guide/` (step by step) -> `docs/methods/`,
`docs/reference/` (details). Put new detail in the lowest layer that fits.
