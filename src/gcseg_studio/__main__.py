"""pixi run gc-studio <data.sis|.tif|.ome.zarr> [--method gc_subtraction]"""
import argparse
import os
import sys

from .config import SampleConfig
from .preview import LocalSource
from .registry import remember


def main(argv=None):
    ap = argparse.ArgumentParser(prog="gc-studio")
    ap.add_argument("data")
    ap.add_argument("--method", default="gc_subtraction")
    ap.add_argument("--calibration", nargs=3, type=float, metavar=("Z_UM", "Y_UM", "X_UM"),
                    help="true full-resolution voxel size, stored in the YAML (e.g. for an uncalibrated .sis)")
    a = ap.parse_args(argv)
    from .app import edit
    src = LocalSource(a.data)
    cfg = SampleConfig.for_data(a.data, a.method)
    cfg.set_data(src.shape, a.calibration or cfg.data.get("calibration_um") or src.voxel_um)
    cfg.save(event="open", source="studio")
    remember(cfg.path, src.shape, str(getattr(src, "dtype", "")), src.voxel_um, a.data)
    edit(src, cfg, os.path.basename(a.data))
    print("parameters saved in", cfg.path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
