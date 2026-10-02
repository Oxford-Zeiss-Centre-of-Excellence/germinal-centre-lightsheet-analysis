"""Optional CUDA backend (cupy). Never required: every caller falls back to the CPU code path.

Enable/disable per run with `use_gpu(flag)` (the runner does this from the `use_gpu` framework parameter);
`GCSEG_DEVICE=cpu` forces CPU globally. Results match the CPU path (exact for the morphology, float32
round-off for Gaussians).
"""
import contextlib
import os

_STATE = {"enabled": True}
_CP = {}


def _load():
    if "ok" not in _CP:
        try:
            import cupy as cp
            import cupyx.scipy.ndimage as cnd
            cp.cuda.runtime.getDeviceCount()
            cp.zeros(1).sum()                       # touches the device: fails fast on a broken driver
            _CP.update(ok=True, cp=cp, cnd=cnd, name=cp.cuda.runtime.getDeviceProperties(0)["name"].decode())
        except Exception as e:                      # noqa: BLE001 - no cupy / no CUDA device / driver issue
            _CP.update(ok=False, why=str(e)[:200])
    return _CP


def available():
    """True if this run may use the GPU (enabled, cupy importable, CUDA device present)."""
    if os.environ.get("GCSEG_DEVICE", "").lower() == "cpu" or not _STATE["enabled"]:
        return False
    return _load()["ok"]


def describe():
    s = _load()
    if not _STATE["enabled"]:
        return "CPU (GPU disabled by parameter)"
    if os.environ.get("GCSEG_DEVICE", "").lower() == "cpu":
        return "CPU (GCSEG_DEVICE=cpu)"
    return ("GPU %s (cupy %s)" % (s["name"], s["cp"].__version__)) if s["ok"] else ("CPU (no GPU: %s)" % s["why"])


@contextlib.contextmanager
def use_gpu(flag):
    old = _STATE["enabled"]
    _STATE["enabled"] = bool(flag)
    try:
        yield
    finally:
        _STATE["enabled"] = old


def modules():
    s = _load()
    return s["cp"], s["cnd"]


def chunk_planes(plane_bytes, halo, n_arrays=4, fraction=0.5):
    """How many z-planes fit in the free GPU memory, given `n_arrays` float32-sized working copies."""
    cp, _ = modules()
    free, _total = cp.cuda.runtime.memGetInfo()
    planes = int(free * fraction // max(1, plane_bytes * n_arrays)) - 2 * halo
    return max(1, planes)
