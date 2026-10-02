"""The accelerated code paths (ellipsoid erosion, label-based fill/size filter, GPU) must reproduce the
reference implementations. GPU tests run only where cupy + a CUDA device exist (`pixi run -e gpu test`)."""
import numpy as np
import pytest
from scipy import ndimage as ndi
from skimage.morphology import remove_small_objects

from gcseg import get_method, gpu, ops

VOX = (4.0, 9.6, 9.6)
needs_gpu = pytest.mark.skipif(not gpu.available(), reason="no cupy / CUDA device in this env")


@pytest.fixture(scope="module")
def blobby():
    rng = np.random.RandomState(7)
    m = ndi.gaussian_filter(rng.rand(41, 60, 58), 2.0) > 0.5
    m[:2] = True                                              # touches the volume border
    return m


@pytest.mark.parametrize("margin", [10.0, 30.0, 47.0])
def test_ellipsoid_erosion_equals_edt(blobby, margin):
    with gpu.use_gpu(False):
        assert np.array_equal(ops.erode_from_surface_p(blobby, VOX, margin, 4), ops.erode_from_surface(blobby, VOX, margin))


def test_fill_holes_equals_scipy(blobby):
    assert np.array_equal(ops.fill_holes(blobby), ndi.binary_fill_holes(blobby))


def test_label_min_size_equals_remove_small_objects(blobby):
    lab, n = ops.label_min_size(blobby, 50)
    ref = remove_small_objects(blobby, 50)
    assert np.array_equal(lab > 0, ref) and n == ndi.label(ref)[1] and lab.max() == n


@needs_gpu
def test_gpu_erosion_equals_cpu(blobby):
    with gpu.use_gpu(False):
        cpu = ops.erode_from_surface_p(blobby, VOX, 30.0)
    with gpu.use_gpu(True):
        assert np.array_equal(ops.erode_from_surface_p(blobby, VOX, 30.0), cpu)


@needs_gpu
def test_gpu_gaussian_close_to_cpu():
    v = np.random.RandomState(3).rand(53, 40, 44).astype(np.float32)
    sig = ops.sigma_px(25.0, VOX)
    with gpu.use_gpu(True):
        g = ops.gaussian_filter_p(v, sig)
    assert np.allclose(g, ndi.gaussian_filter(v, sig), atol=1e-5)


@needs_gpu
def test_gpu_method_matches_cpu(phantom):
    ch1, ch2, _ = phantom
    m = get_method("gc_subtraction")
    p = m.validate(dict(min_vol_um3=5e4, edge_margin_um=20.0, level_sigma_um=200.0))
    vols = {"ref": ch1.astype(np.float32), "gc": ch2.astype(np.float32)}
    with gpu.use_gpu(False):
        cpu = m.run(vols, VOX, **p)
    with gpu.use_gpu(True):
        gpu_lab = m.run(vols, VOX, **p)
    assert cpu.max() == gpu_lab.max() == 3
    a, b = cpu > 0, gpu_lab > 0
    assert 2 * (a & b).sum() / (a.sum() + b.sum()) > 0.999          # float round-off may flip boundary voxels


def test_label_min_size_with_max(blobby):
    lab, n = ops.label_min_size(blobby, 1, 0)
    sizes = np.bincount(lab.ravel())[1:]
    cap = int(np.median(sizes))
    lab2, n2 = ops.label_min_size(blobby, 1, cap)
    assert n2 == int((sizes <= cap).sum()) and np.bincount(lab2.ravel())[1:].max() <= cap
