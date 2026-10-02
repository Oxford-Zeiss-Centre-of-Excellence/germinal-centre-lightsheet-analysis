import os
import sys

import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "adapters", "arivis", "scripts"))


def pytest_configure(config):
    config.addinivalue_line("markers", "arivis: needs a running arivis Pro (skipped otherwise)")


def make_phantom(shape=(48, 120, 120), voxel_um=(4.0, 9.6, 9.6), seed=0):
    """Tissue ellipsoid with a shading gradient, dark-ch1 follicles, ch2-bright GCs in them,
    and a bright ch2+ch1 rim (should not be detected). Returns ch1, ch2 (uint16), gc truth."""
    rng = np.random.RandomState(seed)
    z, y, x = np.indices(shape).astype(np.float32)
    phys = (z * voxel_um[0], y * voxel_um[1], x * voxel_um[2])
    ext = [s * v for s, v in zip(shape, voxel_um)]
    c = [e / 2 for e in ext]
    r = np.sqrt(sum(((p - ci) / (0.46 * e)) ** 2 for p, ci, e in zip(phys, c, ext)))
    tissue = r < 1.0
    shade = 1.0 + 0.6 * (x / shape[2] - 0.5)          # lateral brightness gradient

    ch1 = np.full(shape, 150.0, np.float32)
    ch2 = np.full(shape, 150.0, np.float32)
    ch1[tissue] = 4000.0 * shade[tissue]
    ch2[tissue] = 3000.0 * shade[tissue]
    rim = tissue & (r > 0.93)
    ch1[rim] *= 1.8
    ch2[rim] *= 1.8

    truth = np.zeros(shape, bool)
    centres = [(0.45, 0.40, 0.38), (0.55, 0.62, 0.60), (0.40, 0.76, 0.28)]
    for cz, cy, cx in centres:
        pc = (cz * ext[0], cy * ext[1], cx * ext[2])
        d_f = np.sqrt(sum(((p - q) / rr) ** 2 for p, q, rr in zip(phys, pc, (60.0, 150.0, 150.0))))
        d_g = np.sqrt(sum(((p - q) / rr) ** 2 for p, q, rr in zip(phys, pc, (36.0, 90.0, 90.0))))
        foll = (d_f < 1.0) & tissue
        ch1[foll] = 500.0 * shade[foll]                # follicle: dark in ch1
        ch2[foll] = 400.0 * shade[foll]                 # follicle: dark in both (same ch2/ch1 ratio as tissue, as in real data)
        gc = (d_g < 1.0) & tissue
        ch2[gc] = 7000.0 * shade[gc]                   # GC: bright in ch2 only
        truth |= gc
    ch1 += rng.normal(0, 60, shape)
    ch2 += rng.normal(0, 60, shape)
    return (np.clip(ch1, 0, 65535).astype(np.uint16),
            np.clip(ch2, 0, 65535).astype(np.uint16), truth)


@pytest.fixture(scope="session")
def phantom():
    return make_phantom()


@pytest.fixture(autouse=True)
def _isolated_run_dir(tmp_path, monkeypatch):
    """Tests must never write QA runs into the real <repo>/runs folder (bridge.save_run reads this at call time)."""
    monkeypatch.setenv("GCSEG_RUN_DIR", str(tmp_path / "runs"))
    monkeypatch.setenv("GCSEG_REGISTRY", str(tmp_path / "registry.yaml"))      # never touch the user's registry
