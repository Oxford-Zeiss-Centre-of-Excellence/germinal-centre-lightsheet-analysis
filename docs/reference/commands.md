# Commands

`pixi run batch` runs the whole pipeline and is all most users need ([guide](../guide/3-run.md)). The other commands
run single steps. Add `--help` to any of them for all options.

## The whole pipeline

`pixi run batch projects/<project>.yaml`

| Option | Effect |
|---|---|
| `--only ID ...` | only these samples |
| `--until convert\|segment\|qa\|deliver` | stop after that step (default `deliver`, the last one) |
| `--force` | redo samples that already have a delivery zip |
| `--publish` | copy results to the manifest's `deliver_to`, if no sample failed |
| `--level N` | image resolution to analyse: 0 = full, 1 = 2x binned (default), 2 = 4x binned |

Optional manifest keys, in addition to [those in the guide](../guide/1-prepare-data.md#write-the-manifest):

| Key | Meaning |
|---|---|
| `deliver_to` | folder that `--publish` copies to |
| `publish_as` | `zip` (default) or `folders`: one unpacked folder per sample |
| `qc_reference` | list of `summary.csv` files; `qc.html` highlights values outside their range |

## Settings

| Command | Does |
|---|---|
| `pixi run gc-studio <image>` | browse one sample and edit its settings ([limits of its preview](../guide/2-tune.md#optional-gc-studio)) |
| `pixi run sweep <manifest> --grid name=v1,v2 [--only ID ...]` | compare settings side by side |
| `pixi run gcseg list` | list methods and all their parameters |

## Single steps

`RUN` is a folder such as `runs/my_project/sample1`.

| Command | Writes |
|---|---|
| `pixi run to-zarr --input <tif or folder> [--output X.ome.zarr]` | converted image |
| `pixi run segment <image.ome.zarr>` | run folder with `labels.tif` and `run.json` |
| `pixi run objects RUN` | `objects.csv` |
| `pixi run results RUN` | `results.txt`, `results.json`, `summary.csv` |
| `pixi run ortho RUN` | projections along the three axes |
| `pixi run slices RUN [--n 9]` | outlines on single planes |
| `pixi run montage RUN` | one tile per GC |
| `pixi run fiji RUN [--max-mb 1000]` | Fiji image, labels and outlines |
| `pixi run render RUN [--frames 72] [--size 600x900]` | rotating 3D views |
| `pixi run deliver RUN` | zip with all of the above |
| `pixi run qc runs/<project>` | `qc.html` |
| `pixi run headless <image.ome.zarr> ...` | segment and all outputs, without a manifest |

Used without a manifest, `segment` and `headless` write to `runs/`; set `GCSEG_RUN_DIR` to change that. If you moved
the image after segmenting it, tell the drawing commands where it is with `--raw <image>`.

## Settings file of a sample

`<sample>.gcseg.yaml`, next to the image, holds the method, channels, voxel size, every setting that differs from the
default, and a history of changes and runs. It can be edited by hand; unknown names and values out of range are refused.

## Environments

| Environment | Use |
|---|---|
| `default` | everything |
| `headless` (`pixi run -e headless ...`) | servers: no graphical tool |
| `gpu` (`pixi run -e gpu ...`) | optional NVIDIA acceleration of the smoothing steps |
| `docs` | this website: `pixi run -e docs docs-serve` |

Tests: `pixi run test`.
