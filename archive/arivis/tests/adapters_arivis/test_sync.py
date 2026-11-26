"""arivis-sync: drift report + guarded apply on a COPY of the gold-standard probe document (never on real data)."""
import json
import os
import shutil
import sqlite3

import pytest

from gcseg_arivis import doc, sync

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FIX = os.path.join(ROOT, "tests", "fixtures", "sis_probe")

OLD = ('<pipeline version="4.4"><operations>'
       '<operation type-id="arivis.analysis.selection" id="arivis.analysis.selection1"><settings>'
       '{"FilePath":"X.sis","ImageSetId":"0","Scaling":1.0,"Bounds":{"X1":0,"X2":2159,"Y1":0,"Y2":2559,"Z1":0,"Z2":1363,"T1":0,"T2":0}}'
       '</settings></operation>'
       '<operation type-id="arivis.analysis.segmentation.PythonSegmentationScriptingOperation" '
       'id="arivis.analysis.segmentation.PythonSegmentationScriptingOperation1" name="Python Segmenter - GC subtraction">'
       '<settings>{"ScripFilePath":"C:/old/operation-2/gc_subtraction.py","Parameters":['
       '{"Name":"Seed_threshold","DefaultValue":"0.5","Min":0.0,"Max":10.0,"Type":"float","Value":"0.5"}]}</settings>'
       '</operation></operations></pipeline>')


@pytest.fixture
def docpath(tmp_path):
    for ext in (".sis", ".metadata"):
        shutil.copy(os.path.join(FIX, "sis_probe" + ext), str(tmp_path / ("D" + ext)))
    con = sqlite3.connect(str(tmp_path / "D.metadata"))
    con.executescript("""CREATE TABLE IF NOT EXISTS metadata (id INTEGER PRIMARY KEY, left INTEGER, top INTEGER, right INTEGER,
        bottom INTEGER, scope INTEGER, firstPlane INTEGER, lastPlane INTEGER, firstTick INTEGER, lastTick INTEGER,
        channel INTEGER, name TEXT, content BLOB, revision INTEGER);""")
    con.execute("insert into metadata (id, name, content, revision) values (3, 'ActiveAnalysisPipeline_New', ?, 0)", (b"4",))
    con.execute("insert into metadata (id, name, content, revision) values (4, 'gc_subtraction', ?, 0)", (OLD.encode(),))
    con.commit(); con.close()
    return str(tmp_path / "D.sis")


def test_check_reports_drift_and_clamps_bounds(docpath):
    r = sync.check(docpath)
    assert r["status"] == "drift"
    text = "\n".join(r["changes"])
    assert "Config_file: <missing> -> " in text and "adapters" in text            # YAML path + central script
    roi = next(o for o in doc.pipeline_operations(r["target_xml"]) if o["type"] == sync.ROI_TYPE)["settings"]
    assert roi["FilePath"] == "X.sis"                                              # document-owned key kept
    assert roi["Bounds"] == {"X1": 0, "X2": 1499, "Y1": 0, "Y2": 1699, "Z1": 0, "Z2": 2, "T1": 0, "T2": 0}  # clamped


def test_apply_writes_backup_audit_and_verifies(docpath):
    sync.apply(docpath)
    assert sync.check(docpath)["status"] == "in sync"
    d = doc.ArivisDocument(docpath)
    assert any(f.startswith("D.metadata.bak-") for f in os.listdir(os.path.dirname(docpath)))
    assert any("arivis-sync" in (a["description"] or "") for a in d.audit_trail())
    ops = doc.pipeline_operations(d.pipelines()[0]["xml"])
    py = next(o for o in ops if o["type"] == sync.PY_TYPE)
    assert py["parameters"]["Config_file"].endswith("D.gcseg.yaml") and py["settings"]["ScripFilePath"].endswith("gc_subtraction.py")
    assert os.path.exists(os.path.join(os.path.dirname(docpath), "D.gcseg.yaml"))
    assert sync.apply(docpath)["status"] == "in sync"                              # idempotent
