"""Method registry. A method is a class with a name, input roles, params and run()."""
from typing import Dict, Sequence

from .params import Param, Role

_METHODS = {}   # type: Dict[str, "Method"]


class Method:
    """Subclass, set the class attributes, implement run(), decorate with @register.

    run() receives **binned, in-memory** float32 volumes (z, y, x) keyed by role name, the
    voxel size (z, y, x) in micrometres of that grid, and validated params as kwargs. It returns
    integer labels (0 = background) of the same shape. No I/O, no front-end imports here.
    Long steps should call progress(fraction, message) so front-ends can drive a progress bar.
    """
    name = ""
    title = ""       # human-facing name for front-ends, e.g. "GC Hysteresis"
    summary = ""
    roles = ()      # type: Sequence[Role]
    params = ()     # type: Sequence[Param]

    def run(self, volumes, voxel_um, progress=None, workers=None, **params):
        """`progress`: callable(fraction 0..1, message="") to call as the method advances (may be None).
        `workers`: thread count for CPU-heavy steps (None/0 = all cores); see gcseg.ops *_p helpers."""
        raise NotImplementedError

    def defaults(self):
        return {p.name: p.default for p in self.params}

    def validate(self, given=None):
        """Fill defaults, coerce types, reject unknown names / out-of-range values."""
        given = dict(given or {})
        out = {}
        for p in self.params:
            out[p.name] = p.coerce(given.pop(p.name)) if p.name in given else p.default
        if given:
            raise KeyError("unknown parameter(s) for %s: %s" % (self.name, sorted(given)))
        return out


def register(cls):
    inst = cls()
    if not inst.name or inst.name in _METHODS:
        raise ValueError("method needs a unique name: %r" % inst.name)
    _METHODS[inst.name] = inst
    return cls


def get_method(name) -> Method:
    from . import methods  # noqa: F401  (import registers built-ins)
    try:
        return _METHODS[name]
    except KeyError:
        raise KeyError("unknown method %r; available: %s" % (name, sorted(_METHODS)))


def list_methods():
    from . import methods  # noqa: F401
    return sorted(_METHODS)
