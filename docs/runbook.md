# Routine batch for a new dataset

The standard flow from a collaborator's request to a delivered result:

```
request email -> project manifest -> QA one sample -> full batch -> copy results to RFS -> reply email
```

## 0. Where things live

| What | Where |
|---|---|
| Compute | `kirpc602` (`ssh kirpc602`; 2x RTX A4500; ~94 GB peak RAM per sample at level 1, so one sample at a time) |
| Repository | `~/Projects/Arivis-Germinal-Centre` on kirpc602 |
| Converted data (OME-Zarr + YAML) | `/mnt/Data/kko/gcseg/data/<PROJECT>/` (HDD RAID, ZFS) |
| Collaborator share | RFS mounted at `~/mnt/RFS/<share>` (raw data in, results out) |
| Run folders, summary, zips | `/mnt/Data/kko/gcseg/runs/<PROJECT>/` |
| Logs | `/mnt/Data/kko/gcseg/logs/` |

```bash
ssh kirpc602
cd ~/Projects/Arivis-Germinal-Centre
export PIXI_FROZEN=true
git pull     # or, until the branch is pushed, from the workstation:
             # rsync -a --exclude /data/ --exclude /runs/ --exclude .pixi/ ./ kirpc602:Projects/Arivis-Germinal-Centre/
```

RFS must be mounted on kirpc602 at `~/mnt/RFS` (needs your password; see your mount guide).

## 1. Read the request

Note from the email: share and folder of the raw data, sample ids and groups, channel assignment (which wavelength
is the GC reporter), voxel size (zoom), the readouts wanted (default: GC count, per-GC volume, total GC volume /
spleen volume) and where results should go. Add the dataset to [Datasets & deliveries](datasets.md) straight away.

## 2. Write the project manifest

One YAML per project in `projects/<PROJECT>.yaml`. Example (MT26 X-31 flu):

```yaml
project: MT26_flu
source_root: "/home/kko/mnt/RFS/Mitochondrial fusion/MT26/TATO vs MFAT X-31 lightsheet/RM"
data_root: /mnt/Data/kko/gcseg/data/MT26_flu   # OME-Zarr + <sample>.gcseg.yaml written here
runs_root: /mnt/Data/kko/gcseg/runs/MT26_flu   # run folders, summary.csv, delivery/, batch_status.csv
deliver_to: "/home/kko/mnt/RFS/Mitochondrial fusion/MT26/TATO vs MFAT X-31 lightsheet/gcseg_results"
channels: {gc: 2, ref: 1}                   # 1-based; C01 = 568 tdTomato GC, C00 = 488 reference
params: {seed: 4.0}                          # defaults for new sample YAMLs
samples:
  - {id: RM-1034c, group: TATO, source: "261117_RM-1034c_tato-0d63zoom-448_60p-568_60p-50ms-LR_16-43-48"}
```

| Key | Meaning |
|---|---|
| `source_root` | folder on the mounted share that holds one entry per sample |
| `data_root` | local fast disk for the converted OME-Zarr and the per-sample YAML (never on RFS) |
| `runs_root` | run folders, `summary.csv`, `delivery/` |
| `deliver_to` | RFS folder the deliveries and `summary.csv` are copied to |
| `publish_as` | `folders`: each delivery unpacked into `<deliver_to>/<sample>/` (same content as the zip; replaced atomically, unchanged samples skipped); `zip` (default): the zips themselves. Use folders when kirpc602 can write to the share (test once: create, write, read back, delete) |
| `channels` | 1-based roles: `gc` = GC reporter, `ref` = reference / autofluorescence channel |
| `params` | method parameters written into each **new** sample YAML; an existing YAML (tuned in GC Studio) wins |
| `samples` | `id` (data id; names the run folder and zip), `group` (experimental group, carried into the summary), `source` (entry under `source_root`: a folder of per-(C,Z) OME-TIFF slices or one ImageJ ZCYX `.tif`, detected automatically), optional `calibration_um: [z, y, x]` to override wrong file metadata |

Relative paths are relative to the repository. Generate the `samples` list from the folder names with a shell loop rather than typing it (see `projects/MT26_flu.yaml`).

Check the channel order on one sample before the batch: the GC channel should show compact bright blobs inside
follicles, the reference channel should be dark there.

## 3. Run

From the workstation, `tools/kirpc` wraps the ssh steps (host, repo and paths overridable with `KIRPC_HOST`,
`KIRPC_REPO`, `KIRPC_BASE`):

| Shortcut | Does |
|---|---|
| `tools/kirpc sync` | copy the repo (code only) to kirpc602 and install the `headless` env |
| `tools/kirpc batch <PROJECT> [batch options]` | start the batch in the background; log in `/mnt/Data/kko/gcseg/logs/` |
| `tools/kirpc status <PROJECT>` | per-sample status table, running jobs, last log lines |
| `tools/kirpc log <PROJECT>` | follow the newest log |
| `tools/kirpc qc <PROJECT>` | QC page, see step 4 |

Do not `sync` while a batch runs if `pixi.lock` changed (the env would be rebuilt under the job). Directly on kirpc602:

```bash
L=/mnt/Data/kko/gcseg/logs; mkdir -p $L
# QA first: one sample per acquisition day / setting, stop after ortho + results + montage + GIFs
nohup pixi run -e headless batch projects/<PROJECT>.yaml --only <ID1> <ID2> --until qa > $L/<PROJECT>_qa.log 2>&1 &
# meanwhile convert the rest (I/O bound: ~50 MB/s from RFS); use disjoint --only lists for parallel jobs
nohup pixi run -e headless batch projects/<PROJECT>.yaml --only <ID3> ... --until convert > $L/<PROJECT>_convert.log 2>&1 &
# after QA: everything (finished conversions and delivered samples are skipped), then copy to RFS
nohup pixi run -e headless batch projects/<PROJECT>.yaml --publish > $L/<PROJECT>_full.log 2>&1 &
```

| Option | Effect |
|---|---|
| `--only ID ...` | just these samples |
| `--until convert\|segment\|qa\|deliver` | stop after that step (`qa` = objects + ortho + XY slices + results + montage + rotating GIFs) |
| `--force` | redo samples that already have a delivery zip (e.g. after re-tuning; the QA samples need it to get Fiji/GIFs/zip) |
| `--publish` | copy the deliveries (`publish_as`: folders or zips) + `summary.csv` to `deliver_to` (only if no sample failed) |

Per-sample outcome: `<runs_root>/batch_status.csv` (ok / qa / converted / skipped / failed + error). A failed sample
does not stop the batch; fix it and re-run the same command.

Single steps for one sample (useful for re-runs):

```bash
pixi run -e headless to-zarr --input <tif or slice folder> --output <data_root>/<id>/<id>.ome.zarr
pixi run gc-studio <data_root>/<id>/<id>.ome.zarr     # check channels / tune; writes <id>.gcseg.yaml
GCSEG_RUN_DIR=<runs_root> pixi run -e headless headless <data_root>/<id>/<id>.ome.zarr
```

## 4. QA one sample first

Run the first sample alone and look before starting the rest. The QC page puts every sample of the project on one
page (table against the reference batch, group means, ortho outline + raw projections, first montage page, GC-size
histogram); the batch rewrites it at the end of every run:

```bash
tools/kirpc qc <PROJECT>          # from the workstation: build on kirpc602, copy to runs/<PROJECT>/, open in the browser
pixi run -e headless qc projects/<PROJECT>.yaml     # on kirpc602 itself: <runs_root>/qc.html
```

Values outside the `qc_reference` batches' range (manifest key; e.g. TT26) are highlighted. In the histogram, grey
bars are objects below 1e6 µm³ (~124 µm across): a tall grey peak means many small fragments, i.e. over-segmentation.

What to look for:

- `slices_xy.png` (and full-res pairs in `slices/`): single XY planes, raw | outlines. With dense data the
  ortho MIP is unreadable; here each outline should sit on a bright GC blob in that plane.

- `ortho_labels.png`: outlines sit on bright GC-channel blobs; no outlines along the tissue edge or in haze.
- `montage/montage_001.png`: largest objects first; flagged (orange) objects should be few and plausibly merged or
  elongated.
- `results.txt`: spleen volume plausible for a mouse spleen (the TT26 spleens were 59-88 mm³); GC volume fraction
  in the low-percent range.
- Compare with the earlier batches in [Datasets & deliveries](datasets.md) when the imaging is similar.

If the result is off, tune `seed` / `grow` for that sample in GC Studio (it saves the YAML), re-run that sample,
and decide whether the change belongs in the manifest `params` for all samples. Do not run automatic parameter
searches; record what changed and why in the dataset log.

## 5. Full batch, then deliver

After the full batch:

1. Check `<runs_root>/summary.csv` (has a `group` column) and `batch_status.csv`: one row per sample, `n_flagged` small relative to `n_gc`.
2. Skim each sample's `ortho_labels.png`.
3. `--publish` copies the deliveries (per-sample folders or zips, `publish_as`) and `summary.csv` to `deliver_to` on RFS (zips by hand:
   `rsync -av <runs_root>/delivery/ <runs_root>/summary.csv "<deliver_to>/"`).
4. Verify the zips open from the share.

## 6. Reply

Short reply to the collaborator: where the results are, one line per readout (where to find GC count, per-GC
volumes in `objects.csv`, GC/spleen fraction in `results.txt` and `summary.csv`), how to open the Fiji files
(README.txt in each zip), any flagged samples or caveats, and the method name and analysis grid
(`gc_subtraction`, OME-Zarr level 1). Then update the status row in [Datasets & deliveries](datasets.md).
