"""Make a conda/pixi env's native libraries loadable when arivis launches python.exe directly.

arivis starts the External Python Interpreter without activating the env, so
`<prefix>\\Library\\bin` (MKL/LAPACK/zlib/... DLLs) is not on PATH. numpy imports fine, but
scipy.linalg (pulled in by skimage.measure -> skimage.color) then dies with
`Windows fatal exception 0xc06d007f` (delay-load "procedure not found").

Stdlib only; call before importing numpy/scipy/skimage.
"""
import os
import sys


def dll_dirs(prefix=None):
    prefix = prefix or sys.prefix
    cands = [os.path.join(prefix, p) for p in
             ("Library\\mingw-w64\\bin", "Library\\usr\\bin", "Library\\bin", "Scripts", "bin")]
    return [d for d in cands if os.path.isdir(d)]


def prepare_dll_search_path(prefix=None):
    """Prepend the env's DLL folders to PATH and the DLL search path. Returns the folders added."""
    dirs = dll_dirs(prefix)
    cur = os.environ.get("PATH", "")
    have = [p.lower() for p in cur.split(os.pathsep)]
    new = [d for d in dirs if d.lower() not in have]
    if new:
        os.environ["PATH"] = os.pathsep.join(new + [cur] if cur else new)
    if hasattr(os, "add_dll_directory"):
        for d in dirs:
            try:
                os.add_dll_directory(d)
            except OSError:
                pass
    return dirs
