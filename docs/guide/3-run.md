# 3. Run a whole dataset

**Goal:** results for every sample in the manifest.

```bash
pixi run batch projects/my_project.yaml
```

For each sample this converts the image, segments the GCs, measures them, draws the check images and packs a zip.
Samples run one after another. Segmenting a whole spleen (1.2 billion voxels per channel after 2x binning) takes about
6 minutes on 16 CPU cores and 36 GB of memory; conversion and images come on top.

## Follow progress

The terminal prints each step. `runs/my_project/batch_status.csv` has one line per sample:

| Status | Meaning |
|---|---|
| `ok` | complete |
| `converted`, `segmented`, `qa` | stopped where you asked with `--until` |
| `skipped (done)` | was already complete |
| `failed` | see the `error` column; the other samples still run |

## Stop, restart, redo

| Situation | What to do |
|---|---|
| the run was interrupted, or a sample failed | fix the cause and run the same command; completed samples are skipped |
| you changed the settings of a finished sample ([how](2-tune.md#use-the-settings-for-all-samples)) | `pixi run batch projects/my_project.yaml --only sample1 --force` |
| you added samples | add them to the manifest and run the same command |
| you want results copied to a shared folder | set `deliver_to: /path/to/folder` in the manifest and add `--publish` |

`--force` replaces the earlier results of those samples. To keep them, change `runs_root` first.

## On a server

No screen is needed. The `headless` environment leaves out the graphical tuning tool:

```bash
export PIXI_FROZEN=true
nohup pixi run -e headless batch projects/my_project.yaml > my_project.log 2>&1 &
```

Run one batch at a time unless the machine has memory for several spleens.

Next: [4. Understand the results](4-results.md)
