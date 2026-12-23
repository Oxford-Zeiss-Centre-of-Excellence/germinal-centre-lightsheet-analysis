# 1. Prepare your data

**Goal:** a project manifest that describes your samples, and one converted sample to tune on.

## What your images must look like

Each sample is one 3D stack with **two channels**:

- **GC channel:** GCs are bright (for example a tdTomato reporter)
- **reference channel:** GCs are absent; it shows the tissue background (for example autofluorescence at 488 nm)

Two file layouts are read directly, both 16-bit:

| Layout | Details |
|---|---|
| One TIFF per sample | an uncompressed ImageJ hyperstack with both channels. From any other format: open it in Fiji, *Image > Hyperstacks > Stack to Hyperstack*, then *File > Save As > Tiff*. |
| One folder per sample | one OME-TIFF per channel and plane, as saved by UltraMicroscope II / ImSpector: names contain `_C00_`, `_C01_` and end in `Z0000.ome.tif` |

## Write the manifest

```bash
cp projects/example.yaml projects/my_project.yaml
```

Edit the copy:

```yaml
project: my_project
source_root: /path/to/raw/images
data_root: data/my_project
runs_root: runs/my_project

channels: {gc: 2, ref: 1}

params:
  seed: 4.0
  min_vol_um3: 3.0e+5

samples:
  - {id: sample1, group: control, source: sample1.tif}
  - {id: sample2, group: treated, source: sample2_folder}
```

| Key | What to write |
|---|---|
| `source_root` | the folder that holds your raw images; they are only read, never changed |
| `data_root` | where converted images and each sample's settings are written; use a fast local disk |
| `runs_root` | where results are written |
| `channels` | position of each channel, counting from 1. In a folder layout, `C00` is 1 and `C01` is 2. |
| `params` | starting settings for every sample; those shown are the ones used in the paper |
| `samples` | `id` names the results, `group` is carried into the summary table, `source` is the file or folder inside `source_root` |

Relative paths start at the repository folder. Your manifests stay on your computer: git ignores everything in
`projects/` except the example.

## Convert one sample

```bash
pixi run batch projects/my_project.yaml --only sample1 --until convert
```

This writes two things into `data/my_project/sample1/`:

- `sample1.ome.zarr`: the image in a format that can be read quickly at several resolutions
- `sample1.gcseg.yaml`: the settings for this sample, taken from the manifest

## Check two things before going on

**Voxel size.** All settings are in µm, so a wrong voxel size gives wrong volumes. The conversion prints a line like
`voxel um (z,y,x) = (2.000, 4.7944, 4.7944)`. If it does not match your microscope settings, add the right value to
that sample and run the same command again; the image is not converted twice.

```yaml
  - {id: sample1, group: control, source: sample1.tif, calibration_um: [2.0, 4.794, 4.794]}
```

**Channel order.** If GCs and reference are swapped, the result is meaningless. You will see it immediately in the
preview of the next step: the GC channel shows compact bright spots inside dark follicles.

Next: [2. Tune the settings](2-tune.md)
