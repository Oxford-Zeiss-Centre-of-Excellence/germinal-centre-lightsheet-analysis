# 2. Tune the settings

**Goal:** settings that fit your images, checked on one or a few samples and then used for all of them.

If your images resemble ours (mouse spleen, similar magnification), the values in the example manifest are a good start.
Check them first; you may not need to change anything.

## Check the current settings

```bash
pixi run batch projects/my_project.yaml --only sample1 --until qa
```

Open `runs/my_project/sample1/slices_xy.png` (full-size planes are in the `slices` folder next to it):

| What you see | What to do |
|---|---|
| each outline sits on a bright spot inside a dark follicle, and nearly all visible GCs are outlined | nothing: go to [Use the settings for all samples](#use-the-settings-for-all-samples) |
| no dark follicles with bright spots at all | GC and reference channel are probably swapped: fix `channels` |
| haze or the tissue surface is outlined | raise `seed` |
| clear GCs are missed | lower `seed` |
| outlines are too wide, or neighbouring GCs are merged | raise `grow` |
| outlines are too tight | lower `grow` |
| many tiny specks are outlined | raise `min_vol_um3` |

These three settings are usually enough. Keep `grow` at or below 3 and `seed` at or above 3; other combinations are
refused unless you also change `grow_core`. All settings: [parameter table](../methods/gc_subtraction.md#parameters).

## Compare values side by side

`sweep` runs the whole sample once for every combination of values. It changes no saved setting.

```bash
pixi run sweep projects/my_project.yaml --only sample1 --grid seed=4,5,6 --grid min_vol_um3=1e5,3e5
```

This example makes six runs, each in its own folder in `runs/my_project_sweep/`. Allow several minutes per run for a whole
spleen. Compare their `slices_xy.png` images; the numbers are in `sweep_summary.csv`. Decide from the images: the table
cannot tell you which result is correct.

## Use the settings for all samples

1. Write the chosen values under `params` in `projects/my_project.yaml`.
2. Delete the settings file of every sample converted so far, for example
   `data/my_project/sample1/sample1.gcseg.yaml`. Keep the `.ome.zarr`.

The next run writes new settings files from the manifest.

!!! warning "Do not skip the second step"
    An existing settings file always wins over the manifest, so that hand-tuned samples are never overwritten.

To compare groups, use **the same settings for every sample**, and choose them without looking at group differences.

## Optional: GC Studio

GC Studio is a window for browsing a sample and editing its settings file. It needs a screen.

```bash
pixi run gc-studio data/my_project/sample1/sample1.ome.zarr
```

Every change is saved to `sample1.gcseg.yaml` at once.

!!! warning "Do not choose settings from its preview alone"
    The method compares each GC with the tissue around it, and the preview sees only a small block. It can miss most GCs
    that the full run finds: in one of our tests it showed 1 where the full run found 14. Always confirm on the whole
    sample with the commands above.

Next: [3. Run a whole dataset](3-run.md)
