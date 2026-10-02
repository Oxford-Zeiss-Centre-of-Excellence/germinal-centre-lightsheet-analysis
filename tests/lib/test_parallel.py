"""The threaded helpers must give the same results as the serial code, whatever the chunking."""
import numpy as np
import pytest
from scipy import ndimage as ndi

from gcseg import get_method, ops, runner

VOX = (4.0, 9.6, 9.6)


@pytest.fixture(scope="module")
def vol():
    return np.random.RandomState(3).rand(53, 40, 44).astype(np.float32)     # odd z on purpose


@pytest.mark.parametrize("workers", [1, 3, 16])
def test_gaussian_chunked_equals_serial(vol, workers):
    sigma = ops.sigma_px(25.0, VOX)
    ref = ndi.gaussian_filter(vol, sigma)
    assert np.allclose(ops.gaussian_filter_p(vol, sigma, workers), ref, atol=1e-6)


@pytest.mark.parametrize("workers", [1, 3, 16])
def test_edt_erosion_chunked_equals_serial(workers):
    z, y, x = np.indices((53, 40, 44))
    mask = ((z - 26) / 24.0) ** 2 + ((y - 20) / 18.0) ** 2 + ((x - 22) / 20.0) ** 2 < 1.0
    mask[:3] = True                                         # touches the volume border like real tissue can
    ref = ops.erode_from_surface(mask, VOX, 30.0)
    assert (ops.erode_from_surface_p(mask, VOX, 30.0, workers) == ref).all()


@pytest.mark.parametrize("workers", [1, 5])
def test_bin_block_chunked_equals_serial(vol, workers):
    f = (2, 2, 2)
    assert np.array_equal(ops.bin_block_p(vol, f, workers), ops.bin_block(vol, f))


def test_flatten_is_chunk_invariant(phantom):
    ch1, ch2, _ = phantom
    t = ops.tissue_mask(ch1.astype(np.float32), ch2.astype(np.float32), VOX)
    a = ops.flatten(ch2.astype(np.float32), t, VOX, 200.0, 150.0, workers=1)
    b = ops.flatten(ch2.astype(np.float32), t, VOX, 200.0, 150.0, workers=8)
    assert np.allclose(a, b, atol=1e-5)


def test_method_result_independent_of_worker_count(phantom):
    ch1, ch2, _ = phantom
    m = get_method("gc_subtraction")
    p = m.validate(dict(min_vol_um3=5e4, edge_margin_um=20.0, level_sigma_um=200.0))
    vols = {"ref": ch1.astype(np.float32), "gc": ch2.astype(np.float32)}
    one = m.run(vols, VOX, workers=1, **p)
    many = m.run(vols, VOX, workers=8, **p)
    assert one.max() == 3 and np.array_equal(one, many)


def test_prefetching_upsample_keeps_order():
    lab = np.random.RandomState(1).randint(0, 5, (11, 6, 7)).astype(np.uint16)
    full_shape = (22, 12, 14)
    serial = ops.upsample_labels(lab, (2, 2, 2), full_shape)
    got = list(runner.iter_fullres_labels(lab, (2, 2, 2), full_shape, 4, workers=4, prefetch=3))
    assert [g[0] for g in got] == list(range(0, 22, 4))
    assert np.array_equal(np.concatenate([g[2] for g in got]), serial)
