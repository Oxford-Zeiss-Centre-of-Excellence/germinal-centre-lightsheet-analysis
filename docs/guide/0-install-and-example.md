# 0. Install and run the example

**Goal:** a working installation and a first result.

## What you need

| | |
|---|---|
| System | Linux or Windows, 64-bit. A GPU is not needed. |
| Memory | whole spleen: about 36 GB used at peak, so a 64 GB machine is comfortable. Example: any recent laptop. |
| Disk | a converted copy of each image is kept next to your raw data; allow roughly the size of the raw data again |

## Install

Install [pixi](https://pixi.sh), then:

```bash
git clone https://github.com/Oxford-Zeiss-Centre-of-Excellence/germinal-centre-lightsheet-analysis.git
cd germinal-centre-lightsheet-analysis
pixi install --frozen
```

`--frozen` installs exactly the versions listed in `pixi.lock`. To keep every later command on them too, run
`export PIXI_FROZEN=true` once per terminal (Windows PowerShell: `$env:PIXI_FROZEN="true"`).

Run all commands in this guide from the repository folder.

## Run the example

The example is a piece of one mouse spleen, 3.1 x 3.1 mm wide and 0.5 mm deep, with two channels.

1. Download `example_spleen.tif` (400 MB; **link to be added: EXAMPLE_DATA_DOI**).
2. Create a folder `data` in the repository and put the file there.
3. Run:

    ```bash
    pixi run batch projects/example.yaml
    ```

The last line should report `1 ok, 0 failed`.

## What you should see

Open `runs/example/qc.html` in a browser. The example has **22 GCs**, and `runs/example/example/results.txt` lists
their volumes. In the slice images each cyan outline should sit on a bright spot inside a dark follicle.

!!! note "The example is for testing the workflow, not for biology"
    It is a small piece, so its "spleen volume" is only the tissue inside the piece. GCs near the cut faces are also
    judged against less surrounding tissue: away from the faces, the example finds 18 of the 21 GCs that a run on the
    whole spleen finds there, and no additional ones.

## If something goes wrong

| Message | Meaning |
|---|---|
| `No such file or directory: ... example_spleen.tif` | the file is not in `data/`, or its name differs |
| `bad X server connection. DISPLAY=` | harmless: there is no screen, and the 3D images are drawn without one |
| the run is killed without a message | not enough memory |

Next: [1. Prepare your data](1-prepare-data.md)
