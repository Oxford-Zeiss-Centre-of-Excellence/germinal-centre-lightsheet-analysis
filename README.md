# Germinal centre lightsheet analysis

Find, count and measure **germinal centres (GCs) in 3D** in cleared spleens imaged by lightsheet microscopy.

From a two-channel image stack of each spleen you get:

- the **number of GCs**
- the **volume of every GC**
- the **total GC volume as a percentage of spleen volume**
- images to check the result by eye, and files that open in Fiji

![Rotating 3D views of a whole spleen: the GC channel on the left, the detected GCs on the right](docs/img/spleen_3d.gif)

*One whole mouse spleen in 3D. Left: the GC channel. Right: the 858 GCs the pipeline found, each in its own
colour.*

![The same spleen in 2D: one image plane without and with GC outlines, and close-ups of the 30 largest GCs](docs/img/spleen_check_2d.png)

*Checking the same spleen in 2D. Top: part of one image plane, without and with the GC outlines. Bottom: the 30 largest
GCs, each with its outline, number and volume ("scaled" = shrunk to fit). The pipeline makes these images for every sample.*

## How it works

GCs are bright in one channel (the GC reporter) and absent from the other (the reference). Both channels share the same
background glow and shading, so the pipeline subtracts the matched reference from the GC channel, keeps what stands out
from its surroundings, and removes shapes that are not blob-like. It is classical image analysis: no training data and
no GPU needed. [Method, step by step](docs/methods/gc_subtraction.md)

## Install

You need Linux or Windows and [pixi](https://pixi.sh), which installs everything else at the exact versions we used.

```bash
git clone https://github.com/Oxford-Zeiss-Centre-of-Excellence/germinal-centre-lightsheet-analysis.git
cd germinal-centre-lightsheet-analysis
pixi install --frozen
```

A whole spleen needs about 36 GB of memory; the example runs on a laptop.

## Try the example

Download `example_spleen.tif` (400 MB; **link to be added: EXAMPLE_DATA_DOI**) into a folder called `data`, then:

```bash
pixi run batch projects/example.yaml
```

After about a minute, open `runs/example/qc.html` in a browser. You should see 22 GCs.
[Install and example in detail](docs/guide/0-install-and-example.md)

## Use your own data

One small text file, the *project manifest*, lists your samples and settings. Every step uses it.

**1. Prepare.** Copy the example manifest, fill in your folders, channels and samples, then convert one sample.

```bash
cp projects/example.yaml projects/my_project.yaml
pixi run batch projects/my_project.yaml --only sample1 --until convert
```

[Prepare your data](docs/guide/1-prepare-data.md): file formats, channel order, voxel size

**2. Tune.** Check the outlines on that sample. If they do not match the GCs you see, compare other values side by side.

```bash
pixi run batch projects/my_project.yaml --only sample1 --until qa
pixi run sweep projects/my_project.yaml --only sample1 --grid seed=4,5,6
```

Put the values you choose into the manifest so every sample uses them.
[Tune the settings](docs/guide/2-tune.md): what to change, and in which direction

**3. Run everything.** Finished samples are skipped, so you can stop and restart at any time.

```bash
pixi run batch projects/my_project.yaml
```

[Run a whole dataset](docs/guide/3-run.md): restarting, failures, servers

**4. Read the results.** Start with `qc.html`, then `summary.csv`.

## Where the results are

Everything is in `runs/<project>/`:

| Open this | To see |
|---|---|
| `qc.html` | all samples on one page, to check them by eye |
| `summary.csv` | one row per sample: GC count, GC volume, spleen volume, GC / spleen % |
| `<sample>/results.txt` | the same numbers for one sample, in words |
| `<sample>/objects.csv` | one row per GC: volume, position, shape |
| `<sample>/slices_xy.png` | outlines on single image planes |
| `delivery/<sample>.zip` | everything for one sample, ready to share, with Fiji files |

[Understand the results](docs/guide/4-results.md)

## Read more

| I want to | Go to |
|---|---|
| reproduce the numbers in the paper | [Reproduce the paper](docs/reproduce-paper.md) |
| understand or judge the method | [Method](docs/methods/gc_subtraction.md) |
| look up a command or an output file | [Commands](docs/reference/commands.md), [Outputs](docs/reference/outputs.md) |
| add my own segmentation method | [Adding a method](docs/adding_a_method.md) |

## Cite and reuse

If you use this software, please cite the paper (**reference to be added: PAPER_DOI**) and this repository
([CITATION.cff](CITATION.cff)). The code is released under the [BSD 3-Clause licence](LICENSE).
Questions and problems: please open a GitHub issue.
