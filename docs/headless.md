# Headless pipeline (OME-Zarr, no GUI)

The `gcseg_headless` front end is the arivis adapter's counterpart without a GUI. Both read the same per-sample YAML,
call the same `gcseg.runner`, and write the same run folder (`gcseg.runs`). Every renderer works from that folder,
so a headless run and an arivis run are checked the same way.

```bash
pixi run to-zarr --input data/M434F.tif            # once: data/M434F/M434F.ome.zarr (4-level pyramid, ~2x smaller)
pixi run headless data/M434F/M434F.ome.zarr ...    # = segment + ortho + render, per sample

pixi run segment data/M434F/M434F.ome.zarr [--level 1] [--bin N]
pixi run ortho  [runs/<run>] [--raw DATA]
pixi run render [runs/<run>] [--raw DATA] [--modes volume,surfaces,surfaces-only] [--frames 72] [--fps 15] [--size 600x900]
```

All tasks run in the `headless` env (Python 3.12: Zarr v3, pyvista/VTK). `ortho` and `render` default to the newest
run in `runs/` and to that run's own `source`. arivis runs do not know their document path, so give them `--raw`
(the sample's TIFF or OME-Zarr).

## Segment

- **Grid.** The default is OME-Zarr **level 1** (2x binned in z, y, x; M434F: 902 x 1280 x 1080 at 4.0 / 9.59 µm).
  This is exactly the grid of the validated arivis runs (Input ROI scaling 50 %). `--level 0` gives full resolution
  (8x the memory). A TIFF has only full resolution, so it is binned 2x unless the YAML or `--bin` says otherwise.
- **Parameters** come from `<sample>.gcseg.yaml` next to the data (`data/M434F/M434F.gcseg.yaml`): the method,
  channels, calibration (scaled to the chosen level) and the values tuned in GC Studio. Each run appends a
  `{event: run, source: headless, n_objects, run}` entry to its history.
- **Speed and memory** (16 cores, CPU, level 1). Reading takes about 10-15 s for both channels; the arivis IPC
  pipe needs minutes for the same data. The method dominates: M434F about 10 min, T1014F about 5 min. Peak RAM is
  **about 94 GB** (M434F), so run one sample at a time on a 128 GB machine. `all` runs the samples one after another.
- **Result vs arivis** (default parameters, 2026-10-05): M434F 476 objects (arivis 489), T1014F 588 (arivis 609).
  Level 1 is a 2x2x2 block mean, while arivis resamples its 50 % Input ROI in its own way, so the counts are close but
  not identical.

## Run folder

```
runs/summary.csv      one row per sample (from each run's results.json)
runs/delivery/<sample>.zip   for collaborators: README.txt, results.txt/.json, objects.csv, ortho PNGs, GIFs,
                      montage/, fiji_image.tif + fiji_labels.tif + fiji_roi.zip, all_samples_summary.csv (`pixi run deliver [runs...]`)
runs/<sample>/        one folder per data id; a re-run replaces it
  labels.tif          labels on the analysis grid (uint16, zlib)
  run.json            method, n_objects, geometry (voxel, bin factors, input bounds), params, source, source_level
  ortho_green.png     XY / XZ / YZ maximum projections of the GC channel (green only)
  ortho_labels.png    the same with one outline per object (edge of its own projection, so objects overlapping in depth
                      are each fully encircled; cyan ok, orange flagged - the same style as montage/)
  results.txt         the readouts: number of GCs, GC volumes (total, median, IQR, range), spleen (tissue) volume,
                      GC volume / spleen volume, GCs per mm3 of spleen (+ results.json, machine-readable)
  objects.csv         one row per object: id, volume (um3), equivalent diameter, centroid + bounding box (um),
                      compactness, elongation, flag (ok / non-compact / elongated; same limits as the method)
  montage/            montage_NNN.png: 10 x 10 tiles, one object per 400 um tile (largest first), GC-channel MIP over
                      that object's z-range +/- 20 um, its outline (cyan ok, orange flagged), caption id / volume / flag
  fiji_image.tif      subsampled ImageJ hyperstack (Z C Y X: GC, reference; composite; calibrated in um; <= ~1 GB)
  fiji_labels.tif     the labels on the same subsampled grid (block-centre samples; ids kept) - for viewing; report
                      volumes from labels.tif / objects.csv
  fiji_roi.zip        ROI Manager outlines on fiji_image.tif: one sub-pixel polygon per GC per z-slice, named
                      GC<id>-z<slice> (extra pieces on a slice: b, c, ...), set to that slice; cyan ok, orange flagged
  volume.gif          rotating volume rendering of the GC channel
  surfaces.gif        each connected component as its own coloured surface, inside the (dimmer) volume rendering
  surfaces-only.gif   (--modes surfaces-only) the surfaces alone
```

Single steps on an existing run folder: `pixi run objects [run]`, `pixi run results [run]`, `pixi run montage [run]`,
`pixi run fiji [run] [--max-mb 1000]` (arivis runs: `pixi run arivis-objects / arivis-results / arivis-montage /
arivis-fiji --raw data/<sample>.tif`). The spleen volume in `results.txt` is the method's tissue mask recomputed on
the run's grid (identical to the method's for headless runs).
In Fiji, open `fiji_image.tif` (File > Open, or as a virtual stack with little memory) and `fiji_labels.tif`; the
voxel size is set, so measurements are in um.

`run.json` geometry lets the renderers map the labels onto any copy of the raw data. For an OME-Zarr they read the
pyramid level that matches the label grid, never full resolution.

## Renderings

- **Ortho.** A classic orthogonal layout: XY top-left, YZ to its right (z left to right), XZ below (z top to bottom).
  Z is resampled to the XY pixel size, so every panel has one physical scale (1 mm bar). The images are written at
  native resolution, one pixel per label voxel.
- **Rotation.** The camera orbits the sample's **longest physical axis**, which stays vertical on screen (portrait
  frames, 600x900 by default). An XYZ triad in the lower left shows the data axes, and the title gives the box size. Frame 0
  looks down the shortest axis, i.e. the XY view of these flat samples. The projection is parallel, and the zoom
  fits every angle, so the sample never leaves the frame. The volume is block-averaged to about 480 voxels along the
  longest axis. The labels are sampled to about 900 voxels before `vtkSurfaceNets3D` extracts and smooths all
  surfaces in one pass. Opacity: faint tissue context, more opaque toward the brightest (GC) voxels.

## Linux

- pixi resolves the Windows-only arivis wheel (`C:/Program Files/arivis Pro/...`) whenever it checks the lock file,
  and that fails on Linux. Use the lock as committed: `export PIXI_FROZEN=true` (or `pixi run --frozen ...`).
- After changing `pixi.toml` on Linux, re-lock with `python tools/lock_without_arivis.py`. It puts a metadata-only
  stub of the wheel in place while `pixi lock` runs, then restores the Windows path in `pixi.lock`. The Windows
  entries come out byte-identical.
- No display needed: VTK falls back to EGL (NVIDIA) when there is no X server. The
  `bad X server connection. DISPLAY=` warning it prints is harmless.
- The arivis-only tests skip without the arivis wheel. `pixi run test` (py3.8) and `pixi run test-headless` both pass.
