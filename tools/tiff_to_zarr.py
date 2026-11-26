"""Moved to gcseg_headless.to_zarr (also reads per-(C,Z) OME-TIFF slice folders). Kept as a shim.

pixi run -e headless to-zarr --input data/M434F.tif
"""
from gcseg_headless.to_zarr import main

if __name__ == "__main__":
    main()
