import numpy as np
import pytest
from scipy import ndimage as ndi

from gcseg import Param, get_method, list_methods, ops, runner

VOX = (4.0, 9.6, 9.6)
FAST = dict(min_vol_um3=5e4, edge_margin_um=20.0, level_sigma_um=200.0)


def _dice(a, b):
    return 2.0 * np.logical_and(a, b).sum() / max(1, a.sum() + b.sum())


def test_registry_and_param_validation():
    assert "gc_subtraction" in list_methods()
    m = get_method("gc_subtraction")
    assert m.validate({"seed": "1.5"})["seed"] == 1.5
    with pytest.raises(KeyError):
        m.validate({"nope": 1})
    with pytest.raises(ValueError):
        m.validate({"seed": 99})
    with pytest.raises(KeyError):
        get_method("does_not_exist")
    with pytest.raises(ValueError):
        Param("x", 5, "", 10, 20)          # default outside range


def test_bin_block_and_upsample_roundtrip():
    a = np.arange(5 * 4 * 4, dtype=np.uint16).reshape(5, 4, 4)
    assert ops.bin_block(a, (2, 2, 2)).shape == (3, 2, 2)
    lab = np.random.RandomState(1).randint(0, 4, (5, 6, 7)).astype(np.uint16)
    full = ops.upsample_labels(lab, (2, 2, 2), (10, 12, 14))
    assert (ops.bin_block(full, (2, 2, 2)) == lab).all()
    assert (ops.upsample_labels(lab, (2, 2, 2), (10, 12, 14), 3, 7) == full[3:7]).all()


def _run(phantom, **kw):
    ch1, ch2, _ = phantom
    p = dict(FAST, **kw)
    return get_method("gc_subtraction").run({"ref": ch1, "gc": ch2}, VOX, **get_method("gc_subtraction").validate(p))


def test_recovers_phantom_gcs(phantom):
    lab = _run(phantom)                                   # default: local z-score contrast (seed 5, grow 2)
    assert lab.dtype == np.uint16 and lab.shape == phantom[0].shape
    assert lab.max() == 3
    assert _dice(lab > 0, phantom[2]) > 0.65             # z-score outlines are tighter on flat synthetic plateaus


def test_recovers_phantom_gcs_excess_fraction_mode(phantom):
    lab = _run(phantom, contrast_sigma_um=0.0, seed=0.5, grow=0.3, grow_core=0.4)
    assert lab.max() == 3 and _dice(lab > 0, phantom[2]) > 0.8


def test_no_stray_detections(phantom):
    lab = _run(phantom)
    stray = (lab > 0) & ~ndi.binary_dilation(phantom[2], iterations=4)
    assert stray.sum() < 0.05 * phantom[2].sum()


def test_min_volume_and_no_signal(phantom):
    assert _run(phantom, min_vol_um3=1e8).max() == 0
    ch1, _, _ = phantom
    none = get_method("gc_subtraction").run({"ref": ch1, "gc": ch1}, VOX, **get_method("gc_subtraction").validate(FAST))
    assert none.max() == 0


def test_runner_slabbing_does_not_change_result(phantom):
    ch1, ch2, _ = phantom
    f1 = np.repeat(np.repeat(np.repeat(ch1, 2, 0), 2, 1), 2, 2)       # full-res grid
    f2 = np.repeat(np.repeat(np.repeat(ch2, 2, 0), 2, 1), 2, 2)
    vox_full = (VOX[0] / 2, VOX[1] / 2, VOX[2] / 2)
    chans = [f1, f2]
    read = lambda ch, z0, z1: chans[ch][z0:z1]
    outs = []
    for slab in (4, 24, 1000):
        lab, fac = runner.segment_binned("gc_subtraction", f1.shape, vox_full, read, {"ref": 0, "gc": 1},
                                         FAST, {"slab_z": slab})
        outs.append(lab)
    assert (outs[0] == outs[1]).all() and (outs[1] == outs[2]).all() and outs[0].max() == 3
    full = np.concatenate([s for _, _, s in runner.iter_fullres_labels(outs[0], fac, f1.shape, 30)])
    assert full.shape == f1.shape


def test_broad_gc_channel_haze_is_not_segmented(phantom):
    """Regression (T1014F core cavity): a broad region where ch1 is dim but ch2 is not (so the local gain cannot be
    fitted there and the subtraction leaves a plateau) must not become an object; the compact GCs must still be found."""
    ch1, ch2, truth = phantom
    ch1 = ch1.astype(np.float32).copy()
    ch2 = ch2.astype(np.float32).copy()
    z, y, x = np.indices(ch2.shape)
    band = (np.abs(x - 0.80 * ch2.shape[2]) < 14) & (ch1 > 1000)           # ~270 um wide strip (real core: >500 um)
    ramp = ndi.gaussian_filter(band.astype(np.float32), (2, 5, 5))           # smooth edges like the real core
    ch1 *= 1.0 - 0.65 * ramp                                                 # red dims in the core ...
    ch2 *= 1.0 - 0.10 * ramp                                                 # ... green stays (diffuse ch2 background)
    m = get_method("gc_subtraction")
    p = m.validate(FAST)
    no_bg = m.run({"ref": ch1, "gc": ch2}, VOX, **dict(p, bg_sigma_um=0.0, grow_core=0.0, compact_max=0.0))
    assert (no_bg > 0).sum() > 1.5 * truth.sum(), "test haze no longer reproduces the core-cavity false positive"
    lab = m.run({"ref": ch1, "gc": ch2}, VOX, **p)
    assert lab.max() == 3, "haze segmented as extra object(s)"
    assert _dice(lab > 0, truth) > 0.7


def test_max_volume_drops_large_objects(phantom):
    assert _run(phantom, max_vol_um3=1.0).max() == 0                           # everything is bigger than 1 um3
    assert _run(phantom, max_vol_um3=0.0).max() == 3                           # 0 = no limit


def test_stale_excess_fraction_thresholds_are_refused_in_zscore_mode(phantom):
    """Regression (T1014F, arivis): a pipeline saved before the contrast mode existed kept Seed 0.5 / Grow 0.3; with the
    new z-score default that segmented nearly all tissue. It must fail loudly instead."""
    with pytest.raises(ValueError, match="z-score"):
        _run(phantom, seed=0.5, grow=0.3)                     # contrast_sigma_um default 150
    with pytest.raises(ValueError, match="excess-fraction"):
        _run(phantom, contrast_sigma_um=0.0, seed=5.0, grow=2.0)


def _ball(shape, centre, r_um, vox=VOX):
    zz, yy, xx = np.ogrid[:shape[0], :shape[1], :shape[2]]
    return (((zz - centre[0]) * vox[0]) ** 2 + ((yy - centre[1]) * vox[1]) ** 2 + ((xx - centre[2]) * vox[2]) ** 2) <= r_um ** 2


def test_regrow_cores_cuts_long_tail_but_restores_edge():
    shape = (60, 60, 80)
    gc = _ball(shape, (30, 30, 20), 80.0)
    tail = np.zeros(shape, bool)
    tail[26:34, 27:33, 20:78] = True                            # ~550 um ribbon attached to the GC
    loose = (gc | tail).astype(np.int32)
    core = _ball(shape, (30, 30, 20), 60.0).astype(np.int32)    # strict threshold: inner part of the GC only
    lab, n = ops.regrow_cores(core, loose, VOX, 30.0)
    assert n == 1
    assert (lab[gc] > 0).mean() > 0.97                          # GC edge (20 um from the core) restored
    assert (lab[:, :, 50:] > 0).sum() == 0                      # far part of the tail cut


def test_reshape_noncompact_keeps_ball_removes_sheet():
    shape = (60, 60, 80)
    lab = np.zeros(shape, np.int32)
    lab[_ball(shape, (30, 30, 20), 80.0)] = 1
    lab[20:24, 5:55, 50:78] = 2                                 # 16 um thick sheet
    out, n = ops.reshape_noncompact(lab, VOX, 6.0, 25.0, 4.0, 1e4)
    assert n == 1 and (out[lab == 1] > 0).all() and (out[lab == 2] == 0).all()


def test_core_threshold_outside_seed_grow_is_refused(phantom):
    with pytest.raises(ValueError, match="Core grow"):
        _run(phantom, grow_core=6.0)                          # above Seed 5
