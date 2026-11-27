# Datasets & deliveries

One section per dataset, newest first. Readouts requested by the collaborators for every dataset so far:
**GC count, per-GC volume, and total GC volume relative to spleen volume**. Add a section as soon as a request
arrives; update the status when delivered.

| Dataset | Samples | Format | Status |
|---|---|---|---|
| [MT26 X-31 flu, TATO vs MFAT](#mt26-x-31-flu-tato-vs-mfat) | 10 spleens | per-Z OME-TIFF slices, ~352 GB | delivered 27 Nov 2026 (folders on RFS) |
| [TT26](#tt26) | 7 spleens | ImageJ TIFF | delivered early Nov 2026 |

## MT26 X-31 flu, TATO vs MFAT

| | |
|---|---|
| Imaging | 10 spleens, imaged 17-18 Nov 2026 by Luca on the UltraII, 0.63x zoom |
| Format | per-Z OME-TIFF slices, one folder per spleen, channel files `C00` / `C01`; ~352 GB in total |
| Voxel (z, y, x) | 2 x 4.794 x 4.794 µm for all (0.63x, as TT26). The 17 Nov files (RM-1034c, RM-473e, RM-473f) report 3.776 µm because the wrong magnification was selected in the acquisition software (Luca, 26 Nov 2026); corrected with `calibration_um` in the manifest. |
| Channels | 2: `C01` = 568 nm tdTomato (GC), `C00` = 488 nm (reference) |
| Groups | TATO: RM-1034a/c/e/f, RM-1043b (tube labels differed; Robert confirmed TATO 104.3b, 26 Nov 2026); MFAT: RM-473b/c/e/f, RM-511d |
| Manifest | `projects/MT26_flu.yaml` ([runbook](runbook.md#2-write-the-project-manifest)) |
| Results to | `gcseg_results/` next to the raw data on the RFS share |
| Parameters | `seed 4` (as TT26) + `min_vol_um3 3e5` (TT26: 3e4), chosen 27 Nov 2026 from a sweep of seed 4/5/6 x min_vol 1e5/3e5 on RM-1034a/f and RM-511d: min_vol removes the small speck objects (GC-sized count unchanged, GC/spleen % -0.5 to -0.9 points); seed barely matters, seed 6 drops real GCs on RM-1034f. Objects below ~83 µm equivalent diameter are not counted. |
| Data / runs | kirpc602 `/mnt/Data/kko/gcseg/{data,runs}/MT26_flu`, logs in `/mnt/Data/kko/gcseg/logs/` |
| Status | delivered 27 Nov 2026: `gcseg_results/` (one folder per spleen + `summary.csv`) next to the raw data on RFS. Mean GC count TATO 1454 vs MFAT 917; GC/spleen volume TATO 5.6 % vs MFAT 2.4 % (TT26: 0.3-3.6 %). |

Notes: channel order checked visually (C01 shows the GC blobs). All method parameters are in µm and the voxel is
taken per sample. A manifest `calibration_um` overrides wrong file metadata: the batch writes it into the OME-Zarr
scales and the sample YAML, also for samples converted before it was known (no re-conversion needed).

## TT26

| | |
|---|---|
| Samples | M434Cf, M434F, M454D, T1014B, T1014C, T1014F, T944F |
| Format | one ImageJ ZCYX TIFF per spleen, converted to OME-Zarr |
| Voxel (z, y, x) | 2 x 4.794 x 4.794 µm (analysis grid, level 1: 4 x 9.59 x 9.59 µm) |
| Method | `gc_subtraction`, headless, OME-Zarr level 1 |
| Status | delivered early Nov 2026 (one zip per sample + summary) |

Results (`runs/summary.csv`; volumes in mm³, fraction = total GC volume / spleen volume):

| Sample | GCs | GC volume total (mm³) | Spleen volume (mm³) | GC / spleen (%) | Flagged |
|---|---:|---:|---:|---:|---:|
| M434Cf | 389 | 0.216 | 68.45 | 0.32 | 1 |
| M434F | 591 | 0.394 | 88.16 | 0.45 | 8 |
| M454D | 447 | 0.755 | 79.65 | 0.95 | 4 |
| T1014B | 735 | 1.868 | 68.88 | 2.71 | 10 |
| T1014C | 503 | 0.284 | 58.73 | 0.48 | 3 |
| T1014F | 723 | 2.407 | 66.17 | 3.64 | 15 |
| T944F | 797 | 1.835 | 77.54 | 2.37 | 31 |

"Flagged" counts objects whose shape failed the compactness / elongation check (orange in the QA images); they are
included in the totals and listed in `objects.csv` with their flag.
