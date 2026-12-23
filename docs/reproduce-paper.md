# Reproduce the paper

## Settings

All spleens in the paper were analysed with method `gc_subtraction` and:

| Setting | Paper | Method default |
|---|---|---|
| `seed` | **4** | 5 |
| `grow` | 2 | 2 |
| `min_vol_um3` | **300 000** (about 83 µm across) | 30 000 |
| everything else | default | [parameter table](methods/gc_subtraction.md#parameters) |
| analysis grid | image binned 2x in z, y and x | same |

!!! warning "The defaults alone do not reproduce the paper"
    Two settings differ from the method defaults. `projects/example.yaml` already contains the paper's values, so a
    copy of it does too.

## Steps

1. Install with `pixi install --frozen`, which gives the software versions recorded in `pixi.lock`.
2. Download the image data (**link to be added: PAPER_DATA_DOI**).
3. Copy `projects/example.yaml`, keep `params` as they are, and list the spleens under `samples`
   ([how](guide/1-prepare-data.md)).
4. Run `pixi run batch projects/<your manifest>.yaml`.
5. Compare `runs/<project>/summary.csv` with the paper.

Exact settings are saved with every result, in `runs/<project>/<sample>/run.json`.

## What should match

The method has no random step, and results do not depend on the number of CPU cores. The same image, settings and
software versions should therefore give the same GCs.

## Voxel size

The voxel size changes every volume. If the paper's data description gives a voxel size that differs from the one
stored in an image file, enter it as [`calibration_um`](guide/1-prepare-data.md#check-two-things-before-going-on).
