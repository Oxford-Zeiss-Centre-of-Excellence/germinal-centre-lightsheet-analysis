"""Declarative parameter / channel-role specs. Front-ends (CLI, arivis, napari...) build their
UIs from these; methods never import any front-end."""
from dataclasses import dataclass
from typing import Any, Optional


def _num(v):
    if isinstance(v, float) and v == int(v) and abs(v) < 1e15:
        v = int(v)
    return "%g" % v if isinstance(v, float) else str(v)


@dataclass(frozen=True)
class Param:
    name: str
    default: Any
    description: str = ""
    min: Optional[float] = None
    max: Optional[float] = None
    advanced: bool = False
    label: str = ""          # human-facing name, e.g. "Seed threshold" (front-ends turn it into their own identifier)
    unit: str = ""           # e.g. "um", "um3" (ASCII only)

    def hint(self):
        """Short bracket hint for tooltips: unit | range | default. ASCII only."""
        parts = []
        if self.unit:
            parts.append(self.unit)
        if self.min is not None and self.max is not None:
            parts.append("range %s-%s" % (_num(self.min), _num(self.max)))
        parts.append("default %s" % _num(self.default))
        return "[" + " | ".join(parts) + "]"

    def __post_init__(self):
        if isinstance(self.default, bool) or not isinstance(self.default, (int, float)):
            return
        if self.min is None or self.max is None:
            raise ValueError("numeric Param %r needs min and max" % self.name)
        if not (self.min <= self.default <= self.max):
            raise ValueError("Param %r default outside [min, max]" % self.name)

    def coerce(self, value):
        """Cast to the declared type and range-check."""
        if isinstance(self.default, bool):
            return bool(value)
        if isinstance(self.default, int):
            value = int(value)
        elif isinstance(self.default, float):
            value = float(value)
        else:
            return value
        if not (self.min <= value <= self.max):
            raise ValueError("%s=%r outside [%s, %s]" % (self.name, value, self.min, self.max))
        return value


@dataclass(frozen=True)
class Role:
    """An input image channel a method needs (e.g. 'gc' = the GC signal channel)."""
    name: str
    description: str
    default_channel: int      # 1-based
    label: str = ""           # human-facing name, e.g. "GC channel"


# Parameters owned by the framework, not by a method: analysis-grid binning + transfer size.
FRAMEWORK_PARAMS = (
    Param("bin_xy", 1, "Extra XY binning inside the script (1 = none). Prefer Input ROI > Scaling in the pipeline: it shrinks what arivis has to send.", 1, 16, True, "Bin XY", "x"),
    Param("bin_z", 1, "Extra Z binning inside the script (1 = none).", 1, 16, True, "Bin Z", "x"),
    Param("slab_z", 64, "Planes per read/write transfer (memory vs speed).", 2, 1024, True, "Planes per transfer", "planes"),
    Param("use_gpu", 1, "1 = use an NVIDIA GPU (cupy) when available, else CPU; 0 = CPU only. Results are the same.", 0, 1, True, "Use GPU", "0 or 1"),
    Param("workers", 0, "Worker threads for CPU-heavy steps (0 = auto: all cores).", 0, 256, True, "Worker threads", "threads"),
    Param("voxel_xy_um", 0.0, "Override XY voxel size (0 = use the image calibration, the normal case; verify it in arivis).", 0.0, 100.0, True, "Voxel XY override", "um"),
    Param("voxel_z_um", 0.0, "Override Z voxel size (0 = use the image calibration).", 0.0, 100.0, True, "Voxel Z override", "um"),
)
