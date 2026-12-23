# 4. Understand the results

**Goal:** know which file to open, check the result by eye, and use the numbers.

```
runs/my_project/
  qc.html                 1. check all samples here
  summary.csv             2. one row per sample, for plots and statistics
  batch_status.csv        which samples finished
  sample1/
    results.txt           the numbers in words
    objects.csv           one row per GC
    slices_xy.png         outlines on single planes
    montage/              one small picture per GC
    volume.gif, ...       rotating 3D views, projections, Fiji files
  delivery/sample1.zip    everything for one sample, ready to share
```

## 1. Check by eye first

Open `qc.html`. For every sample, outlines should sit on bright spots inside dark follicles. Be suspicious of a sample
whose spleen volume is very different from the others: part of the tissue may be missing from the image or the mask.
Orange outlines mark unusual shapes, such as two merged GCs. They **are** included in all numbers.

If a sample looks wrong, go back to [2. Tune the settings](2-tune.md).

## 2. Use the numbers

The columns of `summary.csv` you will need most:

| Column | Meaning |
|---|---|
| `sample`, `group` | from the manifest |
| `n_gc` | number of GCs |
| `gc_volume_total_mm3` | volume of all GCs together |
| `gc_volume_median_mm3` | volume of a typical GC |
| `spleen_volume_mm3` | volume of the tissue |
| `gc_volume_fraction_pct` | total GC volume as % of spleen volume |
| `n_flagged` | GCs with an unusual shape |

Volumes of single GCs are in `objects.csv`, in µm³ (1 mm³ = 1 000 000 000 µm³).

**The count depends on the settings more than the volume does.** Many small, dim objects lie near the detection limit:
they change the count but add little volume. Report `seed` and `min_vol_um3` with your numbers, and compare
samples only when they were run with the same settings.

## 3. Look closer in Fiji

1. Open `fiji_image.tif` from the sample folder.
2. Drag `fiji_roi.zip` onto the Fiji window and tick *Show All* in the ROI Manager.

Outlines are named `GC<id>-z<slice>`, with the same `id` as in `objects.csv`. The Fiji files are reduced in size for
viewing; take volumes from `objects.csv`.

Every file and column: [Output files](../reference/outputs.md)
