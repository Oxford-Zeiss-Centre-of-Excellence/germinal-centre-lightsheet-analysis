"""Drive a RUNNING arivis Pro from Python (the 'live loop' used for debugging and regression tests).

Needs arivis open with a document, and the External Python Interpreter set to this env.
Everything happens in a throw-away pipeline named `gcseg_debug`; it is always deleted afterwards and the
previously active pipeline is restored. Nothing is stored in the document.

    pixi run arivis-params adapters/arivis/scripts/gc_subtraction.py     # does arivis see the parameters?

Entry points follow the arivis "Getting Started - Python" guide: App.get_active_viewer() -> get_document().
"""
import contextlib
import os
import sys
import time

TEMP_PIPELINE = "gcseg_debug"
PY_SEGMENTER = "arivis.analysis.segmentation.PythonSegmentationScriptingOperation"
_BASE_PROPS = ("ScriptFilePath", "ObjectNamePattern")


def get_document():
    import arivis
    viewer = arivis.App.get_active_viewer()
    return viewer.get_document()


@contextlib.contextmanager
def temp_pipeline(doc=None):
    """Create a scratch pipeline, yield it, then restore the active pipeline and delete the scratch one.
    (arivis refuses to delete the active pipeline, so switch away first.)"""
    doc = doc or get_document()
    originals = [p for p in doc.get_pipelines() if p.get_name() != TEMP_PIPELINE]
    for stale in [p for p in doc.get_pipelines() if p.get_name() == TEMP_PIPELINE]:     # leftovers of a crashed run
        doc.set_active_pipeline(originals[0])
        doc.delete_pipeline(stale)
    active = doc.get_active_pipeline()
    active_id = active.get_id() if active is not None else None
    pipe = None
    try:
        pipe = doc.create_pipeline(TEMP_PIPELINE)
        _bind_imageset(doc, pipe)
        yield pipe
    finally:
        # Fewest possible GUI events (each one can make arivis try to redraw the output of the user's
        # pipelines -> 'Could not show output for Operation ...' dialogs): switch straight back to the pipeline
        # that was active, then delete ours. Only if there was none, park on any other pipeline.
        target = next((p for p in doc.get_pipelines() if p.get_id() == active_id), None) or (originals[0] if originals else None)
        if target is not None:
            doc.set_active_pipeline(target)
        for p in [q for q in doc.get_pipelines() if q.get_name() == TEMP_PIPELINE]:
            doc.delete_pipeline(p)


def _bind_imageset(doc, pipe):
    """A pipeline created through the API has an Input ROI with ImageSetId '' -> arivis logs
    'Image set not found' on Configure. Point it at the document's first image set (what the GUI does)."""
    try:
        roi = pipe.get_roi()
        if str(roi.get_property_value("ImageSetId")) in ("", "None"):
            roi.set_property_value("ImageSetId", "0")
    except Exception:                             # noqa: BLE001 - cosmetic, never fail the test run for it
        pass


def add_python_segmenter(pipe):
    import arivis_analysis as aa
    return pipe.add_operation(aa.OperationRegistry().get_operation_descriptor(PY_SEGMENTER))


def extracted_parameters(op, script_path, timeout=20.0):
    """Point a Python Segmenter at `script_path` and return {name: default} arivis extracted (empty = GUI shows none)."""
    op.set_property_value("ScriptFilePath", "")                 # failed extractions can stick; always start clean
    time.sleep(0.5)
    op.set_property_value("ScriptFilePath", os.path.abspath(script_path))
    t0 = time.time()
    while time.time() - t0 < timeout:
        names = [n for n in op.get_property_names() if n not in _BASE_PROPS]
        if names:
            return {n: op.get_property_value(n) for n in names}
        time.sleep(0.25)
    return {}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print(__doc__)
        return 2
    rc = 0
    with temp_pipeline() as pipe:
        op = add_python_segmenter(pipe)
        for script in argv:
            params = extracted_parameters(op, script)
            print("%s -> %s" % (script, ("%d parameters" % len(params)) if params else "NO PARAMETERS (see docs/arivis_gotchas.md)"))
            for k, v in params.items():
                print("    %s = %r" % (k, v))
            rc |= 0 if params else 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
