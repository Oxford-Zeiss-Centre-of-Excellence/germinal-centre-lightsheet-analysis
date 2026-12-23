# 2. Tune the settings

**Goal:** settings that fit your images, checked on one or a few samples and then used for all of them.

If your images resemble ours (mouse spleen, similar magnification), start with the values in the example manifest and
go straight to [Check on the whole sample](#check-on-the-whole-sample).

## Adjust on a live preview

GC Studio needs a screen. On a server, use [Compare settings without a screen](#compare-settings-without-a-screen).

```bash
pixi run gc-studio data/my_project/sample1/sample1.ome.zarr
```

1. Choose a large crop (1024 px) and move the z, y and x sliders to a region with clear GCs.
2. Change one value. The preview updates, and the value is saved to `sample1.gcseg.yaml` automatically.
3. Look at several regions: centre and edge, bright and dim.

Start with these three; the others rarely need changing:

| Setting | In the file | Raise it when | Lower it when |
|---|---|---|---|
| **Seed threshold** | `seed` | background is outlined as GCs | clear GCs are missed |
| **Grow threshold** | `grow` | outlines are too wide or GCs merge | outlines are too tight |
| **Min volume** | `min_vol_um3` | many tiny specks are counted | small real GCs are missing |

Keep `grow` below 3 and `seed` above 3, or also change the advanced setting *Core grow threshold* (3), which must lie
between them; other combinations are refused.

Hover over any setting for its meaning, or see the [full list](../methods/gc_subtraction.md#parameters).
A preview sees only a small region, so its outlines can differ slightly from the final result.

## Check on the whole sample

```bash
pixi run batch projects/my_project.yaml --only sample1 --until qa
```

Open `runs/my_project/qc.html` and `runs/my_project/sample1/slices_xy.png`.

| Good | Not good, and what to try |
|---|---|
| each outline sits on a bright spot inside a dark follicle | outlines along the tissue surface or in haze: raise `seed` |
| nearly all visible GCs are outlined | many are missed: lower `seed` |
| few orange (unusual shape) objects | many long or merged shapes: raise `grow` |

Repeat until you are satisfied; `--until qa` always starts the segmentation again with the current settings.

## Use the settings for all samples

Write the chosen values under `params` in `projects/my_project.yaml`.

!!! warning "Settings are fixed for a sample when it is converted"
    The manifest `params` are only used for samples that have no `<sample>.gcseg.yaml` yet, so that tuned settings are
    never overwritten. If you converted other samples before choosing the values, delete their `.gcseg.yaml` files
    (not the `.ome.zarr`); the next run writes them again from the manifest.

To compare groups, use **the same settings for every sample** and choose them without looking at group differences.

## Compare settings without a screen

`sweep` runs several values side by side, without changing any saved setting. The samples must be converted.

```bash
pixi run sweep projects/my_project.yaml --only sample1 --grid seed=4,5,6 --grid min_vol_um3=1e5,3e5
```

This makes six runs in `runs/my_project_sweep/`. Compare the `slices_xy.png` images and the table
`sweep_summary.csv`, then put your choice into the manifest **and** into `sample1.gcseg.yaml`. Decide from the images:
the table cannot tell you which result is correct.

Next: [3. Run a whole dataset](3-run.md)
