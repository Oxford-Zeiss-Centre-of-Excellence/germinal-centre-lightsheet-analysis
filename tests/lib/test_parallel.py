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


def _field(seed=0, shape=(41, 46, 52)):
    rs = np.random.RandomState(seed)
    return ndi.gaussian_filter(rs.randn(*shape).astype(np.float32), 1.5) * 6.0


def _hyst_ref(f, low, high, min_vox):
    from skimage.filters import apply_hysteresis_threshold
    return ops.label_min_size(ops.fill_holes(apply_hysteresis_threshold(f, low, high)), min_vox)


@pytest.mark.parametrize("workers", [1, 4])
@pytest.mark.parametrize("seed", [0, 1, 2])
def test_hysteresis_objects_equals_reference(seed, workers):
    f = _field(seed)
    ref, nr = _hyst_ref(f, 0.8, 2.0, 5)
    lab, n = ops.hysteresis_objects(f, 0.8, 2.0, 5, workers)
    assert n == nr and np.array_equal(lab, ref)


def test_hysteresis_objects_nested_shell_and_diagonal_holes():
    f = np.zeros((30, 30, 30), np.float32)
    zz, yy, xx = np.indices(f.shape)
    r = np.sqrt((zz - 15) ** 2 + (yy - 15) ** 2 + (xx - 15) ** 2)
    f[(r > 9) & (r < 12)] = 5.0                          # hollow shell ...
    f[r < 3] = 5.0                                       # ... with a separate object inside its cavity
    f[2:5, 2:5, 20:23] = 5.0                             # two blocks touching only along an edge (diagonal)
    f[5:8, 5:8, 20:23] = 5.0
    f[3, 3, 21] = f[6, 6, 21] = 5.0
    ref, nr = _hyst_ref(f, 1.0, 4.0, 1)
    lab, n = ops.hysteresis_objects(f, 1.0, 4.0, 1, 3)
    assert n == nr and np.array_equal(lab, ref)


@pytest.mark.parametrize("workers", [1, 4])
def test_core_labels_equals_full_volume_hysteresis(workers):
    f = _field(5)
    loose, _ = _hyst_ref(f, 0.8, 2.0, 5)
    ref, _ = _hyst_ref(f, 1.4, 2.0, 5)
    assert np.array_equal(ops.core_labels(f, loose, 1.4, 2.0, 5, workers), ref)


def test_local_mean_coarse_upsampled_equals_local_mean(vol):
    w = vol > 0.4
    field, sup = ops.local_mean(vol, w, VOX, 40.0)
    fc, dc, f = ops.local_mean_coarse(lambda a, b: (vol[a:b], w[a:b]), vol.shape, VOX, 40.0, workers=3)
    assert np.array_equal(ops.upsample_labels(fc, f, vol.shape), field)
    assert np.array_equal(ops.upsample_labels(dc, f, vol.shape), sup)


@pytest.mark.parametrize("workers", [1, 4])
def test_object_loops_independent_of_worker_count(workers):
    f = _field(7)
    loose, _ = _hyst_ref(f, 0.8, 2.0, 5)
    core = ops.core_labels(f, loose, 1.4, 2.0, 5, 1)
    a, na = ops.regrow_cores(core, loose, VOX, 20.0, 1)
    b, nb = ops.regrow_cores(core, loose, VOX, 20.0, workers)
    assert na == nb and np.array_equal(a, b)
    c, nc = ops.reshape_noncompact(a, VOX, 4.0, 10.0, 4.0, 1e3, workers=1)
    d, nd = ops.reshape_noncompact(a, VOX, 4.0, 10.0, 4.0, 1e3, workers=workers)
    assert nc == nd and np.array_equal(c, d)
