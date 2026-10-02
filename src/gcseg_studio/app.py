"""GC Studio: per-data parameter editor with a quick preview (PyQt5). Looks like arivis Pro (light Fusion theme).

    pixi run gc-studio data/M434F/M434F.sis          # also .tif / .ome.zarr
Opened from the arivis Python Segmenter (Open GC Studio checkbox) on the data arivis serves; OK continues the run.
Every change auto-saves to the data's sibling YAML (gcseg_studio.config).
"""
import os
import sys

# Import the numeric stack (MKL/LAPACK DLLs) BEFORE PyQt5: importing Qt first changes the Windows DLL search order,
# after which scipy.linalg (pulled in by scikit-image) dies with 0xC06D007F. See docs/arivis_gotchas.md 15.
import numpy as np  # noqa: E402
import scipy.linalg  # noqa: E402,F401
import skimage.measure  # noqa: E402,F401
from PyQt5 import QtCore, QtGui, QtWidgets  # noqa: E402

from gcseg import FRAMEWORK_PARAMS, get_method

from . import preview as pv
from .config import SampleConfig

ARIVIS_QSS = """
QWidget { font-family: 'Segoe UI'; font-size: 9pt; color: #1e1e1e; }
QDialog, QMainWindow { background: #f0f0f0; }
QGroupBox { border: 1px solid #c8c8c8; border-radius: 2px; margin-top: 14px; background: #f7f7f7; }
QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 4px; color: #333; font-weight: 600; }
QDoubleSpinBox, QSpinBox, QComboBox, QLineEdit { background: #ffffff; border: 1px solid #b4b4b4; padding: 1px 3px; min-height: 18px; }
QDoubleSpinBox:focus, QSpinBox:focus { border: 1px solid #0078d7; }
QPushButton { background: #e1e1e1; border: 1px solid #adadad; padding: 3px 14px; min-height: 18px; }
QPushButton:hover { background: #e5f1fb; border-color: #0078d7; }
QPushButton#primary { background: #0078d7; color: white; border-color: #0067b8; }
QLabel#hint { color: #6d6d6d; font-size: 8pt; }
QStatusBar, QLabel#status { color: #333; }
"""


class _Worker(QtCore.QObject):
    done = QtCore.pyqtSignal(object)
    failed = QtCore.pyqtSignal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    @QtCore.pyqtSlot()
    def run(self):
        try:
            self.done.emit(self.fn())
        except Exception as e:                              # noqa: BLE001 - surfaced in the status line
            self.failed.emit("%s: %s" % (type(e).__name__, e))


class StudioDialog(QtWidgets.QDialog):
    def __init__(self, source, config, title="", run_mode=False, parent=None):
        super().__init__(parent)
        self.source, self.cfg = source, config
        self.method = config.method
        self.setWindowTitle("GC Studio - %s%s" % (self.method.title or self.method.name, (" - " + title) if title else ""))
        self.resize(1180, 720)
        self.widgets = {}
        self._thread = None
        self._pending = False
        self.result_preview = None

        root = QtWidgets.QHBoxLayout(self)
        left = QtWidgets.QVBoxLayout()
        root.addLayout(left, 0)
        root.addWidget(self._build_preview(), 1)

        left.addWidget(self._group("Channels", [("ch:" + r.name, r.label or r.name, r.description, r.default_channel,
                                                 1, max(1, source.shape[1]), 0) for r in self.method.roles]))
        basic = [p for p in self.method.params if not p.advanced]
        adv = [p for p in self.method.params if p.advanced]
        left.addWidget(self._group("Parameters", [self._prow(p) for p in basic]))
        self.adv_box = self._group("Advanced", [self._prow(p) for p in adv] +
                                   [self._prow(p, "fw:") for p in FRAMEWORK_PARAMS if p.name not in ("slab_z", "workers")])
        self.adv_box.setCheckable(True)
        self.adv_box.setChecked(False)
        self.adv_box.toggled.connect(self._toggle_adv)
        self._toggle_adv(False)
        left.addWidget(self.adv_box)
        left.addStretch(1)
        self.path_label = QtWidgets.QLabel("Saved to: %s" % config.path)
        self.path_label.setObjectName("hint")
        self.path_label.setWordWrap(True)
        left.addWidget(self.path_label)
        buttons = QtWidgets.QHBoxLayout()
        self.btn_reset = QtWidgets.QPushButton("Defaults")
        self.btn_reset.clicked.connect(self._reset)
        buttons.addWidget(self.btn_reset)
        buttons.addStretch(1)
        self.btn_cancel = QtWidgets.QPushButton("Cancel")
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_ok = QtWidgets.QPushButton("Run" if run_mode else "Close")
        self.btn_ok.setObjectName("primary")
        self.btn_ok.clicked.connect(self.accept)
        buttons.addWidget(self.btn_cancel)
        buttons.addWidget(self.btn_ok)
        left.addLayout(buttons)

        self._load_values()
        self._debounce = QtCore.QTimer(self, singleShot=True, interval=700)
        self._debounce.timeout.connect(self._changed_commit)
        self._schedule_preview()

    def done(self, r):
        """Never destroy the dialog while a preview worker thread is running (Qt aborts the process otherwise)."""
        self._pending = False
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait(30000)
        super().done(r)

    def wait_preview(self, timeout_s=60.0):
        import time
        t0 = time.time()
        while (self._thread is not None or self._pending) and time.time() - t0 < timeout_s:
            QtWidgets.QApplication.processEvents()
            time.sleep(0.02)
        return self._thread is None

    # ---------------------------------------------------------------- form
    def _prow(self, p, prefix=""):
        return (prefix + p.name, p.label or p.name, "%s %s" % (p.hint(), p.description), p.default, p.min, p.max,
                3 if isinstance(p.default, float) else 0)

    def _group(self, title, rows):
        box = QtWidgets.QGroupBox(title)
        form = QtWidgets.QFormLayout(box)
        form.setLabelAlignment(QtCore.Qt.AlignLeft)
        for key, label, tip, default, lo, hi, decimals in rows:
            if decimals:
                w = QtWidgets.QDoubleSpinBox()
                w.setDecimals(decimals)
                w.setSingleStep(max((hi - lo) / 200.0, 10 ** -decimals))
            else:
                w = QtWidgets.QSpinBox()
            w.setRange(lo, hi)
            w.setToolTip(tip)
            w.setKeyboardTracking(False)
            w.valueChanged.connect(self._changed)
            lab = QtWidgets.QLabel(label)
            lab.setToolTip(tip)
            form.addRow(lab, w)
            self.widgets[key] = w
        return box

    def _toggle_adv(self, on):
        lay = self.adv_box.layout()
        for i in range(lay.count()):
            item = lay.itemAt(i).widget()
            if item is not None:
                item.setVisible(on)

    def _load_values(self):
        for key, w in self.widgets.items():
            w.blockSignals(True)
            kind, name = key.split(":", 1) if ":" in key else ("p", key)
            v = {"ch": self.cfg.channels, "fw": self.cfg.framework}.get(kind, self.cfg.params)[name]
            w.setValue(v)
            w.blockSignals(False)

    def values(self):
        params, fw, ch = {}, {}, {}
        for key, w in self.widgets.items():
            kind, name = key.split(":", 1) if ":" in key else ("p", key)
            {"ch": ch, "fw": fw}.get(kind, params)[name] = w.value()
        return params, fw, ch

    def _reset(self):
        self.cfg.data["params"], self.cfg.data["framework"] = {}, {}
        self.cfg.validate()
        self._load_values()
        self._changed()

    def _changed(self, *_):
        self._debounce.start()

    def _changed_commit(self):
        params, fw, ch = self.values()
        try:
            self.cfg.set(params, fw, ch)
            self.cfg.save(event="edit", source="studio")                    # auto-save on every change
            self.status.setText("saved")
        except (ValueError, KeyError) as e:
            self.status.setText("not saved: %s" % e)
            return
        self._schedule_preview()

    # ---------------------------------------------------------------- preview
    def _build_preview(self):
        w = QtWidgets.QGroupBox("Quick preview")
        lay = QtWidgets.QVBoxLayout(w)
        bar = QtWidgets.QHBoxLayout()
        z, _c, y, x = self.source.shape
        self.crop_size = QtWidgets.QComboBox()
        for s in (256, 384, 512, 768, 1024):
            if s <= max(y, x):
                self.crop_size.addItem("%d px" % s, s)
        self.crop_size.setCurrentIndex(min(2, self.crop_size.count() - 1))
        self.cz = QtWidgets.QSlider(QtCore.Qt.Horizontal); self.cz.setRange(0, z - 1); self.cz.setValue(z // 2)
        self.cy = QtWidgets.QSlider(QtCore.Qt.Horizontal); self.cy.setRange(0, y - 1); self.cy.setValue(y // 2)
        self.cx = QtWidgets.QSlider(QtCore.Qt.Horizontal); self.cx.setRange(0, x - 1); self.cx.setValue(x // 2)
        for lab, wdg in (("Crop", self.crop_size), ("z", self.cz), ("y", self.cy), ("x", self.cx)):
            bar.addWidget(QtWidgets.QLabel(lab)); bar.addWidget(wdg, 1 if wdg is not self.crop_size else 0)
        for wdg in (self.cz, self.cy, self.cx):
            wdg.sliderReleased.connect(self._schedule_preview)
        self.crop_size.currentIndexChanged.connect(self._schedule_preview)
        btn = QtWidgets.QPushButton("Preview")
        btn.clicked.connect(self._schedule_preview)
        bar.addWidget(btn)
        lay.addLayout(bar)
        views = QtWidgets.QHBoxLayout()
        self.img_slice = QtWidgets.QLabel(alignment=QtCore.Qt.AlignCenter)
        self.img_mip = QtWidgets.QLabel(alignment=QtCore.Qt.AlignCenter)
        for im, cap in ((self.img_slice, "centre slice"), (self.img_mip, "max projection")):
            col = QtWidgets.QVBoxLayout()
            im.setMinimumSize(380, 380)
            im.setStyleSheet("background:#202020;")
            col.addWidget(im, 1)
            c = QtWidgets.QLabel(cap); c.setObjectName("hint"); c.setAlignment(QtCore.Qt.AlignCenter)
            col.addWidget(c)
            views.addLayout(col)
        lay.addLayout(views, 1)
        self.status = QtWidgets.QLabel("")
        self.status.setObjectName("status")
        lay.addWidget(self.status)
        return w

    def crop(self):
        s = int(self.crop_size.currentData() or 512)
        z, _c, y, x = self.source.shape
        def span(n, size, c):
            size = min(size, n); a = int(np.clip(c - size // 2, 0, n - size)); return a, a + size
        return span(z, max(16, s // 8), self.cz.value()) + span(y, s, self.cy.value()) + span(x, s, self.cx.value())

    def _schedule_preview(self):
        if self._thread is not None:
            self._pending = True
            return
        params, fw, ch = self.values()
        crop = self.crop()
        self.status.setText("previewing crop z%d-%d y%d-%d x%d-%d ..." % crop)
        z, _c, y, x = self.source.shape
        vox = self.cfg.voxel_for((z, y, x), self.source.voxel_um)
        fn = lambda: pv.run_preview(self.source, self.method.name, params, fw, ch, crop, vox)
        self._thread = QtCore.QThread(self)
        self._worker = _Worker(fn)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.done.connect(self._show)
        self._worker.failed.connect(lambda msg: self._finish("preview failed: " + msg))
        self._thread.start()

    def _finish(self, msg):
        self.status.setText(msg)
        self._thread.quit(); self._thread.wait(); self._thread = None
        if self._pending:
            self._pending = False
            self._schedule_preview()

    def _show(self, res):
        self.result_preview = res
        lab, gc = res["labels"], res["gc"]
        k = lab.shape[0] // 2
        self._put(self.img_slice, pv.overlay_rgb(gc[k], lab[k]))
        self._put(self.img_mip, pv.overlay_rgb(gc.max(0), lab.max(0)))
        self._finish("%d objects in crop | %.1f s | voxel %s um" % (res["n_objects"], res["seconds"],
                                                                     "x".join("%.2f" % v for v in res["voxel_um"])))

    @staticmethod
    def _put(label, rgb):
        rgb = np.ascontiguousarray(rgb)
        h, w, _ = rgb.shape
        img = QtGui.QImage(rgb.data, w, h, 3 * w, QtGui.QImage.Format_RGB888).copy()
        label.setPixmap(QtGui.QPixmap.fromImage(img).scaled(label.size(), QtCore.Qt.KeepAspectRatio,
                                                            QtCore.Qt.SmoothTransformation))


_APP = None


def app_instance():
    """The QApplication, kept alive at module level: if the caller drops the return value, PyQt would destroy it and
    the next widget kills the process (0xC0000409)."""
    global _APP
    if _APP is None:
        _APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication(["gc-studio"])
        _APP.setStyle("Fusion")
        _APP.setStyleSheet(ARIVIS_QSS)
    return _APP


def edit(source, config, title="", run_mode=False):
    """Open the studio modally. Returns True if accepted (OK/Run/Close), False if cancelled. Config auto-saves."""
    app = app_instance()
    dlg = StudioDialog(source, config, title, run_mode)
    dlg.setWindowFlags(dlg.windowFlags() | QtCore.Qt.WindowStaysOnTopHint | QtCore.Qt.WindowMinMaxButtonsHint)
    ok = dlg.exec_() == QtWidgets.QDialog.Accepted
    if ok:
        params, fw, ch = dlg.values()
        config.set(params, fw, ch)
        config.save(event="studio-ok", source="studio")
    app.processEvents()
    return ok
