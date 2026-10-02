# Probe: (1) can a Python Segmenter run open a PyQt5 window (and does arivis wait for it)?
#        (2) what document identity / file path can a running script see (for reading the .sis directly)?
# Run it as the script of a Python Segmenter on any small document (e.g. data/sis_probe/sis_probe.sis).
# Writes %TEMP%/gcseg_qt_probe.txt. Creates no objects.
import arivis_parameter


@arivis_parameter.add_arivis_parameters(Show_window=True)
def main(Show_window):
    import os
    import sys
    import tempfile
    import time
    import traceback
    out = open(os.path.join(tempfile.gettempdir(), "gcseg_qt_probe.txt"), "w")

    def rec(msg):
        out.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), msg))
        out.flush()
    rec("python %s %s" % (sys.version.split()[0], sys.executable))
    try:
        from gcseg_arivis.env import prepare_dll_search_path
        rec("dll dirs %s" % prepare_dll_search_path())
    except Exception as e:                               # noqa: BLE001
        rec("no gcseg_arivis: %s" % e)
    # --- identity of the document being analysed -------------------------------------------------------------
    try:
        import arivis_operation
        ctx = arivis_operation.Operation.get_context()
        inp = ctx.get_input()
        b = inp.get_bounds()
        rec("input bounds %s" % ((b.x1, b.x2, b.y1, b.y2, b.z1, b.z2),))
        rec("input/context attributes: %s | %s" % ([m for m in dir(inp) if not m.startswith("_")],
                                                   [m for m in dir(ctx) if not m.startswith("_")]))
    except Exception:                                    # noqa: BLE001
        rec("context error\n" + traceback.format_exc())
    try:
        import arivis
        v = arivis.App.get_active_viewer()
        d = v.get_document()
        rec("active viewer document: %r" % (d.get_name() if d else None))
        for m in ("get_file_path", "get_path", "get_filename", "get_file_name"):
            if hasattr(d, m):
                rec("  document.%s() = %r" % (m, getattr(d, m)()))
        rec("  document attributes: %s" % [m for m in dir(d) if not m.startswith("_")])
        p = d.get_active_pipeline()
        roi = p.get_roi() if p else None
        if roi is not None:
            rec("  active pipeline %r, Input ROI properties: %s" % (p.get_name(), {n: roi.get_property_value(n) for n in roi.get_property_names()}))
    except Exception:                                    # noqa: BLE001
        rec("live API error\n" + traceback.format_exc())
    rec("cwd %s | env ARIVIS*: %s" % (os.getcwd(), {k: v for k, v in os.environ.items() if "ARIVIS" in k.upper() or "VISION" in k.upper()}))
    # --- Qt window --------------------------------------------------------------------------------------------
    if int(Show_window):
        try:
            from PyQt5 import QtCore, QtWidgets
            app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(["gcseg-probe"])
            dlg = QtWidgets.QMessageBox()
            dlg.setWindowTitle("gcseg Qt probe")
            dlg.setText("Qt works inside an arivis Python Segmenter run.\nClick OK to continue the pipeline.")
            dlg.setWindowFlags(dlg.windowFlags() | QtCore.Qt.WindowStaysOnTopHint)
            t0 = time.time()
            dlg.exec_()
            rec("Qt dialog shown and closed after %.1f s" % (time.time() - t0))
        except Exception:                                # noqa: BLE001
            rec("Qt error\n" + traceback.format_exc())
    rec("done")
    out.close()
