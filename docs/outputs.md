# Outputs: run folder and delivery zip

Every front end writes the same **run folder** (`gcseg.runs`); every renderer (`gcseg.render`) reads only that folder
plus the raw data it points to; `gcseg.deliver` packs it for collaborators. Missing parts are rendered on demand, so
`pixi run deliver <run>` on a bare run folder still produces a complete zip (except the GIFs outside the `headless`
env, which need pyvista).

## Run folder: `runs/<sample>/`

One folder per data id; a re-run replaces it. Written by `segment`, then filled by the render steps.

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

Across samples: **`runs/summary.csv`**, one row per run (refreshed by `results`) with the columns `sample, n_gc,
gc_volume_total_mm3, gc_volume_median_mm3, gc_volume_mean_mm3, gc_volume_q1_mm3, gc_volume_q3_mm3,
gc_volume_min_mm3, gc_volume_max_mm3, gc_eq_diameter_median_um, spleen_volume_mm3, gc_volume_fraction_pct,
gc_per_mm3_spleen, n_flagged, flagged_volume_pct, method, run`.

How the numbers are made:

- **GC volume** = voxel count x voxel volume on the analysis grid (`labels.tif`), never the subsampled Fiji labels.
- **Spleen volume** = the method's own tissue mask (`ops.tissue_mask` on both channels) recomputed on the label grid;
  for headless runs that is the mask the method used.
- **Flags** come from shape only (compactness >= 6 or elongation >= 4, the method's limits). Flagged GCs are counted
  in all totals; `flagged_volume_pct` says how much of the GC volume they carry.

## Project level: `<runs_root>/`

| File | Content |
|---|---|
| `summary.csv` | one row per sample (`results.json`), with `group` / `project` columns for batch runs |
| `batch_status.csv` | per-sample batch outcome: ok / qa / converted / skipped / failed + error, seconds, time |
| `qc.html` | QC page over all samples (`pixi run -e headless qc`, also written at the end of every batch) |
| `delivery/<sample>.zip` | the delivery zips |

## Delivery zip: `runs/delivery/<sample>.zip`

`pixi run deliver [runs...]` writes one zip per sample:

```
<sample>/README.txt              what each file is, how to open it in Fiji (generated per sample, voxel size filled in)
<sample>/results.txt, results.json, objects.csv
<sample>/ortho_green.png, ortho_labels.png, volume.gif, surfaces.gif
<sample>/montage/montage_NNN.png
<sample>/fiji_image.tif, fiji_labels.tif, fiji_roi.zip
all_samples_summary.csv          copy of <runs>/summary.csv at delivery time
```

Not in the zip: `labels.tif` and `run.json` (full analysis grid, internal). PNG/GIF are stored, everything else
deflated; the zip is written as `.part` and renamed when complete. Typical size 150-170 MB per spleen (TT26).

Opening in Fiji (also in each README.txt): open `fiji_image.tif`, then drag `fiji_roi.zip` onto Fiji (or ROI Manager
> More > Open) and tick *Show All*. The voxel size is set, so measurements are in µm; report volumes from
`objects.csv` / `results.txt`.

## Legacy arivis run folders

Run folders written by the retired arivis front end have no `source` in `run.json` (arivis never exposed the
document path). Every render step and `deliver` accept `--raw data/<sample>.tif` (or `.ome.zarr`) for them.
