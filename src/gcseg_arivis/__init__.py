"""arivis Pro front-end for gcseg. The ONLY package that touches arivis; gcseg never imports it.

Generated Python Segmenter scripts do `from gcseg_arivis.bridge import run_method`, so they only
need this package installed in the arivis External Python Interpreter env (pixi installs it
editable) and can live anywhere, e.g. inside a .zpipeline bundle.
"""
