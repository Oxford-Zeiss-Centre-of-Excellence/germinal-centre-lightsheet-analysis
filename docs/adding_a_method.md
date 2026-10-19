# Adding a segmentation method

A method is one file in `src/gcseg/methods/`. It must not import arivis, tifffile, zarr or matplotlib.

```python
# src/gcseg/methods/my_method.py
from ..params import Param, Role
from ..registry import Method, register
from .. import ops

@register
class MyMethod(Method):
    name = "my_method"                        # unique; also the arivis script name
    summary = "One line: what it does."
    roles = (Role("gc", "Channel where GCs are bright.", 2),)
    params = (
        Param("threshold", 0.5, "Basic parameter shown first in arivis.", 0.0, 1.0),
        Param("sigma_um", 5.0, "Shown under the [Advanced] block.", 0.0, 100.0, advanced=True),
    )

    def run(self, volumes, voxel_um, threshold, sigma_um):
        gc = volumes["gc"]                    # float32 (z, y, x), already binned; voxel_um is that grid's size
        ...
        return labels                         # uint16/uint32, 0 = background, same shape as gc
```

Then:

1. Import it in `src/gcseg/methods/__init__.py`.
2. Add a synthetic-phantom test in `tests/lib/` (see `test_method_and_ops.py`).
3. `pixi run gen-arivis my_method` writes `adapters/arivis/scripts/my_method.py`; commit it.
   `tests/adapters_arivis` fails if a checked-in script is stale or has arivis-illegal parameters.
4. `pixi run gcseg run --input ... --method my_method --param threshold=0.4` for CLI use.

Rules of thumb
- Python >= 3.8 syntax (arivis external interpreter): no `X | Y` types, no `match`, no `list[int]`.
- Numeric `Param`s need `min`/`max`; floats stay floats (arivis shows int sliders for int bounds).
- Binning / slab size / channel plumbing belong to the framework, not the method.
- Methods that need whole-volume context at full resolution (no binning) can set `bin_xy=bin_z=1`
  via `--frame`/the `adv_bin_*` sliders; if one needs tiling with overlap, extend `runner` rather
  than reading files inside the method.

## Document it

Each method has its own page, `docs/methods/<name>.md` (steps, parameters, why, known limits), linked from the
README documentation table. See [docs/methods/gc_subtraction.md](methods/gc_subtraction.md).
