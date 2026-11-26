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
| Converted data (OME-Zarr + YAML) | `/mnt/Data/kko/gcseg/<PROJECT>/` |
| Collaborator share | RFS mounted at `~/mnt/RFS/<share>` (raw data in, results out) |
| Run folders | `runs/<PROJECT>/` in the repository (gitignored) |

```bash
ssh kirpc602
cd ~/Projects/Arivis-Germinal-Centre
export PIXI_FROZEN=true
git pull
```

## 1. Read the request

Note from the email: share and folder of the raw data, sample ids and groups, channel assignment (which wavelength
is the GC reporter), voxel size (zoom), the readouts wanted (default: GC count, per-GC volume, total GC volume /
spleen volume) and where results should go. Add the dataset to [Datasets & deliveries](datasets.md) straight away.

## 2. Write the project manifest

One YAML per project in `projects/<PROJECT>.yaml`. Example (MT26 X-31 flu):

```yaml
project: MT26_flu
source_root: "/home/kko/mnt/RFS/Mitochondrial fusion/MT26/TATO vs MFAT X-31 lightsheet/RM"
source_format: slice_folder        # per-Z OME-TIFF slices, C00/C01 files (or: tif = one ImageJ ZCYX tif)
data_root: /mnt/Data/kko/gcseg/MT26_flu     # OME-Zarr + <sample>.gcseg.yaml written here
runs_root: runs/MT26_flu                    # run folders, summary.csv, delivery/
deliver_to: "/home/kko/mnt/RFS/Mitochondrial fusion/MT26/TATO vs MFAT X-31 lightsheet/gcseg_results"
channels: {gc: 2, ref: 1}                   # 1-based; C01 = 568 tdTomato GC, C00 = 488 reference
params: {seed: 4.0}                          # defaults for new sample YAMLs
samples:
  - {id: RM-1034c, group: TATO, source: "261117_RM-1034c_tato-0d63zoom-448_60p-568_60p-50ms-LR_16-43-48"}
```

| Key | Meaning |
|---|---|
| `source_root` | folder on the mounted share that holds one entry per sample |
| `source_format` | `slice_folder`: one folder of per-Z OME-TIFFs per sample, channels as `C00` / `C01` files; `tif`: one ImageJ ZCYX TIFF per sample |
| `data_root` | local fast disk for the converted OME-Zarr and the per-sample YAML (never on RFS) |
| `runs_root` | run folders, `summary.csv`, `delivery/` |
| `deliver_to` | RFS folder the delivery zips and `summary.csv` are copied to |
| `channels` | 1-based roles: `gc` = GC reporter, `ref` = reference / autofluorescence channel |
| `params` | method parameters written into each **new** sample YAML; an existing YAML (tuned in GC Studio) wins |
| `samples` | `id` (data id; names the run folder and zip), `group` (experimental group, carried into the summary), `source` (entry under `source_root`) |

Check the channel order on one sample before the batch: the GC channel should show compact bright blobs inside
follicles, the reference channel should be dark there.

## 3. Run

!!! note "Being implemented"
    The `batch` task (convert + segment + render + deliver from a manifest) is being added to the `headless` env.
    Until it lands, run the single steps below per sample.

```bash
pixi run -e headless batch projects/<PROJECT>.yaml                 # all samples
```

Long runs: start them in `tmux` (or `nohup ... > runs/<PROJECT>/batch.log 2>&1 &`) so they survive a dropped ssh.

Equivalent single steps for one sample (useful for QA and re-runs):

```bash
pixi run to-zarr --input data/<id>.tif          # ImageJ TIFF -> data/<id>/<id>.ome.zarr (once)
pixi run gc-studio data/<id>/<id>.ome.zarr      # optional: check channels / tune; writes <id>.gcseg.yaml
pixi run headless data/<id>/<id>.ome.zarr       # segment + ortho + results + objects + montage + Fiji + GIFs
pixi run deliver runs/<id>                      # delivery zip
```

Run folders go to `runs/` unless `GCSEG_RUN_DIR` points elsewhere (e.g. `GCSEG_RUN_DIR=runs/<PROJECT>`). Per-Z slice
folders (`source_format: slice_folder`) are converted by the batch; `to-zarr` on its own takes an ImageJ TIFF.

## 4. QA one sample first

Run the first sample alone and look before starting the rest:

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

1. Check `runs/<PROJECT>/summary.csv`: one row per sample, `n_flagged` small relative to `n_gc`.
2. Skim each sample's `ortho_labels.png`.
3. Copy `runs/<PROJECT>/delivery/*.zip` and `runs/<PROJECT>/summary.csv` to `deliver_to` on RFS (the batch does
   this; by hand: `rsync -av --progress runs/<PROJECT>/delivery/ runs/<PROJECT>/summary.csv "<deliver_to>/"`).
4. Verify the zips open from the share.

## 6. Reply

Short reply to the collaborator: where the results are, one line per readout (where to find GC count, per-GC
volumes in `objects.csv`, GC/spleen fraction in `results.txt` and `summary.csv`), how to open the Fiji files
(README.txt in each zip), any flagged samples or caveats, and the method name and analysis grid
(`gc_subtraction`, OME-Zarr level 1). Then update the status row in [Datasets & deliveries](datasets.md).
