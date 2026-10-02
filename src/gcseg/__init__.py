"""gcseg: reusable segmentation methods for light-sheet volumes. No front-end dependencies."""
from .params import FRAMEWORK_PARAMS, Param, Role  # noqa: F401
from .registry import Method, get_method, list_methods, register  # noqa: F401

__version__ = "0.1.0"
