# Output files

A complete list. For what to open first, see [Understand the results](../guide/4-results.md).

## Per sample: `runs/<project>/<sample>/`

A new run of the same sample replaces this folder.

| File | Written by | Content |
|---|---|---|
| `labels.tif` | `segment` (`gcseg.runs`) | labels on the analysis grid, (z, y, x), uint16 (uint32 above 65 534 objects), zlib; 0 = background, id = GC |
| `run.json` | `segment` | method, parameters, `n_objects`, geometry (`voxel_um_zyx`, bin factors, input bounds), `source` + `source_level`, time |
| `results.txt`, `results.json` | `results` (`render/results.py`) | **the readouts**: GC count, GC volume total / median / IQR / range, equivalent diameter, spleen (tissue) volume, GC volume / spleen volume, GCs per mm³ of spleen, flagged count and volume share |
| `objects.csv` | `objects` (`render/objects.py`) | one row per GC: id, `volume_um3`, equivalent diameter, centroid and bounding box (µm), compactness, elongation, `flag` (`ok` / `non-compact` / `elongated`) |
| `ortho_green.png` | `ortho` (`render/ortho.py`) | XY / YZ / XZ maximum projections of the GC channel, one physical scale, 1 mm bar |
| `ortho_labels.png` | `ortho` | the same with one outline per GC (cyan ok, orange flagged) and a legend |
| `slices_xy.png` | `slices` (`render/slices.py`) | 9 single XY planes through the GC z range, outlines of the objects cut by each plane (readable when the MIP is too dense) |
| `slices/xy_z<um>.png` | `slices` | each of those planes at full grid resolution: GC channel alone \| with outlines |
| `montage/montage_NNN.png` | `montage` (`render/montage.py`) | 10 x 10 tiles, one GC per 400 µm tile, largest first; GC-channel MIP over its depth, outline, caption id / volume / flag |
| `fiji_image.tif` | `fiji` (`render/fiji.py`) | subsampled, calibrated ImageJ hyperstack (Z C Y X: GC, reference), <= ~1 GB (`--max-mb`) |
| `fiji_labels.tif` | `fiji` | labels on the same subsampled grid (ids kept); for viewing only |
| `fiji_roi.zip` | `fiji` (`render/imagej_roi.py`) | ROI Manager outlines: one sub-pixel polygon per GC per slice, named `GC<id>-z<slice>` |
| `volume.gif`, `surfaces.gif` | `render` (`render/volume.py`, pyvista) | rotating volume rendering; per-GC coloured surfaces inside the dimmed volume |

Across samples: **`summary.csv`**, one row per sample with the columns `sample, group, project, n_gc,
gc_volume_total_mm3, gc_volume_median_mm3, gc_volume_mean_mm3, gc_volume_q1_mm3, gc_volume_q3_mm3,
gc_volume_min_mm3, gc_volume_max_mm3, gc_eq_diameter_median_um, spleen_volume_mm3, gc_volume_fraction_pct,
gc_per_mm3_spleen, n_flagged, flagged_volume_pct, method, run`.

How the numbers are made:

- **GC volume** = voxel count x voxel volume on the analysis grid (`labels.tif`), never the subsampled Fiji labels.
- **Spleen volume** = the method's own tissue mask (`ops.tissue_mask` on both channels) recomputed on the label grid;
  the same mask the method used.
- **Flags** come from shape only (compactness >= 6 or elongation >= 4, the method's limits). Flagged GCs are counted
  in all totals; `flagged_volume_pct` says how much of the GC volume they carry.

## Per project: `runs/<project>/`

| File | Content |
|---|---|
| `summary.csv` | one row per sample |
| `batch_status.csv` | per-sample batch outcome: status, error, seconds, time |
| `qc.html` | check page over all samples, written at the end of every batch |
| `delivery/<sample>.zip` | the delivery zips |

## Delivery zip: `runs/<project>/delivery/<sample>.zip`

```
<sample>/README.txt              what each file is, how to open it in Fiji (generated per sample, voxel size filled in)
<sample>/results.txt, results.json, objects.csv
<sample>/ortho_green.png, ortho_labels.png, volume.gif, surfaces.gif
<sample>/montage/montage_NNN.png
<sample>/fiji_image.tif, fiji_labels.tif, fiji_roi.zip
all_samples_summary.csv          copy of summary.csv at delivery time
```

Not in the zip: `labels.tif` and `run.json` (full analysis grid, internal). PNG/GIF are stored, everything else
deflated; the zip is written as `.part` and renamed when complete. About 150 MB per whole spleen.

Opening in Fiji (also in each README.txt): open `fiji_image.tif`, then drag `fiji_roi.zip` onto Fiji (or ROI Manager
> More > Open) and tick *Show All*. The voxel size is set, so measurements are in µm; report volumes from
`objects.csv` / `results.txt`.
