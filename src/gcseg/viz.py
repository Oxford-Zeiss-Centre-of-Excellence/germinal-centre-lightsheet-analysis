"""Sanity-check thumbnails: orthogonal MIPs of a channel with the mask contour overlaid."""
import numpy as np
from scipy import ndimage as ndi


def _norm(a, lo=0.5, hi=99.8):
    l, h = np.percentile(a, [lo, hi])
    return np.clip((a - l) / max(h - l, 1e-6), 0, 1)


def save_mip_overlay(vol, mask, voxel_um, path, title=""):
    """vol, mask: (z, y, x) on the same grid. Top row: MIP; bottom row: MIP + mask contour."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    mask = mask > 0
    asp = voxel_um[0] / voxel_um[1]
    views = [("XY (MIP over Z)", 0, 1.0), ("XZ (MIP over Y)", 1, asp), ("YZ (MIP over X)", 2, asp)]
    fig, axs = plt.subplots(2, 3, figsize=(18, 13))
    for j, (name, ax, a) in enumerate(views):
        img, msk = _norm(vol.max(axis=ax)), mask.max(axis=ax)
        if ax == 2:
            img, msk = img.T, msk.T
        rgb = np.dstack([img] * 3)
        rgb[msk & ~ndi.binary_erosion(msk)] = (1, 0.1, 0.1)
        axs[0, j].imshow(img, cmap="gray", aspect=a)
        axs[0, j].set_title(name + (" | " + title if title else ""))
        axs[1, j].imshow(rgb, aspect=a)
        axs[1, j].set_title("mask contour")
        axs[0, j].axis("off")
        axs[1, j].axis("off")
    fig.tight_layout()
    fig.savefig(path, dpi=70)
    plt.close(fig)
