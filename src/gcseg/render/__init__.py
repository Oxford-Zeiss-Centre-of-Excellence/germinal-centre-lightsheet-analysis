"""QA rendering of a run folder (gcseg.runs) against its raw data, for every front end.

    grid    raw channel sampled onto the label grid (any pyramid level / scaled arivis input)
    ortho   XY / XZ / YZ maximum projections of the GC (green) channel, plain and with label outlines (matplotlib)
    volume  rotating volume / per-object surface renderings as GIFs (pyvista + VTK, offscreen; `headless` env)
"""
