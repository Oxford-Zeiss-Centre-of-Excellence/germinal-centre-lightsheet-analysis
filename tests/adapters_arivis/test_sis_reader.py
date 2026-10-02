"""SIS pixel decoding, pinned against a position-encoded probe converted by arivis Pro 4.4 (tests/fixtures/sis_probe).

The probe (3 planes x 2 channels x 1700 x 1500, uint16): channel 0 = x + 1, channel 1 = y + 1 + 4096 * z.
It also contains one stale tile offset (arivis rewrote the tile at the end of the file), exercising the fallback."""
import os

import numpy as np
import pytest

from gcseg_arivis.sis import SisPlaneReader

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FIXTURES = os.path.join(ROOT, "tests", "fixtures", "sis_probe")   # gold standard: converted by arivis Pro 4.4.0
PROBE = os.path.join(FIXTURES, "sis_probe.sis")                     # fresh conversion
PROBE_STALE = os.path.join(FIXTURES, "sis_probe_stale_offset.sis")  # older conversion with one stale tile offset


def probe_truth():
    Z, Y, X = 3, 1700, 1500
    yy, xx = np.mgrid[0:Y, 0:X]
    st = np.empty((Z, 2, Y, X), np.uint16)
    for z in range(Z):
        st[z, 0] = xx + 1
        st[z, 1] = yy + 1 + 4096 * z
    return st


def test_probe_geometry():
    r = SisPlaneReader(PROBE)
    assert r.shape == (3, 2, 1700, 1500)
    assert (r.tw, r.th, r.nx, r.ny) == (500, 850, 3, 2)


def test_probe_decodes_bit_exact():
    r = SisPlaneReader(PROBE)
    truth = probe_truth()
    for z in range(3):
        for c in range(2):
            assert np.array_equal(r.read_plane(z, c), truth[z, c]), (z, c)


def test_probe_with_stale_offset_is_recovered():
    r = SisPlaneReader(PROBE_STALE)
    truth = probe_truth()
    for z in range(3):
        for c in range(2):
            assert np.array_equal(r.read_plane(z, c), truth[z, c]), (z, c)
    assert r.relocations == [(3836, 262962)]                # the one stale index entry, recovered


@pytest.mark.skipif(not os.path.exists(os.path.join(ROOT, "data", "M434F", "M434F.sis")), reason="no real data")
def test_real_document_matches_source_tiff():
    import tifffile
    try:
        r = SisPlaneReader(os.path.join(ROOT, "data", "M434F", "M434F.sis"))
    except PermissionError:
        pytest.skip("M434F.sis is open in arivis")
    tif = tifffile.memmap(os.path.join(ROOT, "data", "M434F.tif"))
    for z in (0, 901, r.shape[0] - 1):
        for c in (0, 1):
            assert np.array_equal(r.read_plane(z, c), np.asarray(tif[z, c])), (z, c)


PROBE_DIR = FIXTURES


@pytest.mark.parametrize("name", ["probe_big_u16", "probe_u8", "probe_f32"])
def test_more_probes_decode_bit_exact(name):
    """Larger / multi-channel / 8-bit / float probes made by tools/make_sis_probes.py and converted in arivis."""
    import sys
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    from make_sis_probes import truth
    path = os.path.join(PROBE_DIR, name + ".sis")
    if not os.path.exists(path):
        pytest.fail("gold-standard fixture %s missing" % path)
    try:
        r = SisPlaneReader(path)
    except PermissionError:
        pytest.skip("%s is open in arivis" % name)
    t = truth(name)
    assert r.shape == t.shape and r.dtype.newbyteorder("=") == t.dtype
    for z in range(t.shape[0]):
        for c in range(t.shape[1]):
            assert np.array_equal(r.read_plane(z, c), t[z, c]), (name, z, c)


def test_pyramid_levels_are_exact_subsamplings():
    """Level L+1 of the stored pyramid = level L at even rows and even columns (decimation, not averaging)."""
    path = os.path.join(PROBE_DIR, "probe_big_u16.sis")
    if not os.path.exists(path):
        pytest.fail("gold-standard fixture missing")
    r = SisPlaneReader(path)
    assert r.zoom_levels == 2 and r.level_shapes() == [(4100, 4500), (2050, 2250), (1025, 1125)]
    lv = r.read_levels(1, 2)
    for a, b in zip(lv, lv[1:]):
        assert np.array_equal(a[::2, ::2], b)
