"""Read-only arivis document reader (gcseg.io.arivis_doc) against a synthetic document with the real 4.4 schema,
plus an optional check against the real data documents when present."""
import json
import os
import sqlite3

import pytest

from gcseg.io import arivis_doc as doc

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

PIPE_XML = ('<!--Created by arivis Pro 4.4.0--><pipeline version="4.4"><operations>'
            '<operation type-id="arivis.analysis.selection" id="arivis.analysis.selection1"><settings>'
            '{"Scaling":0.5,"Bounds":{"X1":0,"X2":9,"Y1":0,"Y2":9,"Z1":0,"Z2":4},"CropInputData":false}</settings></operation>'
            '<operation type-id="arivis.analysis.segmentation.PythonSegmentationScriptingOperation" '
            'id="arivis.analysis.segmentation.PythonSegmentationScriptingOperation1" name="Python Segmenter - GC subtraction">'
            '<inputs>[{}]</inputs><settings>{"ScripFilePath":"zpipeline:operation-2\\\\gc_subtraction.py",'
            '"Parameters":[{"Name":"Seed_threshold","DefaultValue":"0.5","Min":0.0,"Max":10.0,"Type":"float","Value":"0.6"}]}'
            '</settings></operation></operations></pipeline>')

SIS_XML = ('<Header><TimeStamps created="01.10.2026 13:47:57" modified="01.10.2026 17:42:40"/><Scopes maxId="1" default="0">'
           '<Scope id="1" name="0" visibleName="SAMPLE.tif" scopeType="0"><MetaData>'
           '<PixelSize width="4.794" height="4.794" depth="2.0"/></MetaData>'
           '<Channels><Channel id="0"/><Channel id="1"/></Channels><Plane id="1"/><Plane id="2"/></Scope></Scopes></Header>')


@pytest.fixture
def fake_doc(tmp_path):
    base = str(tmp_path / "SAMPLE")
    body = "{\n             SISVersion = 3.7\n" + SIS_XML + "\n}\n"
    head = "#Single Image Stack\nHeader = %019d\n" % len(body.encode())
    with open(base + ".sis", "wb") as f:
        f.write((head + body).encode() + b"\0" * 64)
    con = sqlite3.connect(base + ".metadata")
    con.executescript("""
        CREATE TABLE metadata (id INTEGER PRIMARY KEY, left INTEGER, top INTEGER, right INTEGER, bottom INTEGER,
            scope INTEGER, firstPlane INTEGER, lastPlane INTEGER, firstTick INTEGER, lastTick INTEGER, channel INTEGER,
            name TEXT, content BLOB, revision INTEGER);
        CREATE TABLE metadata_tags (id INTEGER PRIMARY KEY, tag TEXT, owner INTEGER, revision INTEGER);
        CREATE TABLE auditTrail(id INTEGER PRIMARY KEY, user TEXT, modificationTime TEXT, json TEXT);
        CREATE TABLE versioned_tile_descriptors (id INTEGER PRIMARY KEY, plane_id INTEGER, tile_index INTEGER,
            revision INTEGER, channel_id INTEGER, position INTEGER, size INTEGER, compression INTEGER,
            is_current INTEGER, belongs_to_saved_state INTEGER);
    """)
    con.execute("insert into metadata (id, name, content, revision) values (1, 'SourceDimensions', ?, 0)", (b'{"Unspecific":0}',))
    con.execute("insert into metadata (id, name, content, revision) values (3, 'ActiveAnalysisPipeline_New', ?, 1)", (b"4",))
    con.execute("insert into metadata (id, name, content, revision) values (4, 'gc_subtraction', ?, 1)", (PIPE_XML.encode(),))
    con.execute("insert into metadata (id, name, content, revision) values (5, 'old', ?, 1)", (PIPE_XML.encode(),))
    con.execute("insert into auditTrail values (1, 'u', '10/02/2026 08:51:23', ?)",
                (json.dumps({"Description": "Saved Pipeline(s)", "ChangedValues": []}),))
    con.executemany("insert into versioned_tile_descriptors values (?,?,?,0,?,?,?,1,1,1)",
                    [(i, i // 2, 0, i % 2, i * 100, 100) for i in range(4)])
    con.commit(); con.close()
    con = sqlite3.connect(base + ".objects")
    con.executescript("""
        CREATE TABLE Objects (Id INTEGER PRIMARY KEY, Name TEXT, Bounds_X1 INTEGER, Bounds_X2 INTEGER, Bounds_Y1 INTEGER,
            Bounds_Y2 INTEGER, Bounds_Z1 INTEGER, Bounds_Z2 INTEGER, Bounds_T1 INTEGER, Bounds_T2 INTEGER,
            Color INTEGER, Scope_Id INTEGER);
        CREATE TABLE Tags (Id INTEGER PRIMARY KEY, Name TEXT NOT NULL, Scope_Id INTEGER NOT NULL, Data TEXT);
        CREATE TABLE Objects2Tags (Object_Id INTEGER NOT NULL, Tag_Id INTEGER NOT NULL);
        CREATE TABLE FeatureValues (Id INTEGER PRIMARY KEY, Identifier TEXT NOT NULL, Name TEXT, Unit TEXT,
            Type INTEGER NOT NULL, Feature_Id INTEGER NOT NULL);
        CREATE TABLE Features_Double (Id INTEGER PRIMARY KEY, Value FLOAT NOT NULL, Info_Id INTEGER NOT NULL,
            Object_Id INTEGER NOT NULL);
    """)
    con.execute("insert into Objects values (1, 'GC #1', 2, 5, 3, 6, 0, 1, 0, 0, 0, 1)")
    con.execute("insert into Objects values (2, 'GC #2', 7, 8, 7, 9, 2, 4, 0, 0, 0, 1)")
    con.execute("insert into Tags values (1, 'Python Segmenter - GC subtraction', 1, NULL)")
    con.executemany("insert into Objects2Tags values (?, 1)", [(1,), (2,)])
    con.execute("insert into FeatureValues values (1, 'vol', 'Volume', 'um3', 0, 1)")
    con.executemany("insert into Features_Double values (?, ?, 1, ?)", [(1, 1234.5, 1), (2, 99.0, 2)])
    con.commit(); con.close()
    return base + ".sis"


def test_header(fake_doc):
    h = doc.ArivisDocument(fake_doc).header()
    assert h["sis_version"] == "3.7" and h["created"] == "01.10.2026 13:47:57"
    sc = h["scopes"][0]
    assert sc["name"] == "SAMPLE.tif" and sc["pixel_size_um"] == {"width": 4.794, "height": 4.794, "depth": 2.0}
    assert len(sc["channels"]) == 2 and sc["n_planes"] == 2


def test_pipelines_active_and_operations(fake_doc):
    d = doc.ArivisDocument(fake_doc)
    pipes = d.pipelines()
    assert [p["name"] for p in pipes] == ["gc_subtraction", "old"]
    assert [p["active"] for p in pipes] == [True, False]                     # ActiveAnalysisPipeline_New -> row 4
    ops = doc.pipeline_operations(pipes[0]["xml"])
    assert [o["type"].split(".")[-1] for o in ops] == ["selection", "PythonSegmentationScriptingOperation"]
    assert ops[0]["settings"]["Scaling"] == 0.5
    assert ops[1]["parameters"] == {"Seed_threshold": "0.6"}


def test_audit_tiles_objects(fake_doc):
    d = doc.ArivisDocument(fake_doc)
    assert d.audit_trail()[0]["description"] == "Saved Pipeline(s)"
    assert d.tiles() == {"tiles": 4, "planes": 2, "channels": 2, "bytes": 400, "compression_codes": {1: 4}}
    assert d.tags() == [{"id": 1, "name": "Python Segmenter - GC subtraction", "scope": 1, "n_objects": 2}]
    objs = d.objects("Python Segmenter - GC subtraction")
    assert [o["bbox_xyz"] for o in objs] == [[[2, 5], [3, 6], [0, 1]], [[7, 8], [7, 9], [2, 4]]]
    assert objs[0]["features"] == {"Volume [um3]": 1234.5}


def test_reader_never_writes(fake_doc):
    before = {ext: os.path.getmtime(fake_doc[:-4] + ext) for ext in (".sis", ".metadata", ".objects")}
    d = doc.ArivisDocument(fake_doc)
    d.summary(); d.objects()
    with pytest.raises(sqlite3.OperationalError):                             # connections are read-only
        con = doc._ro(d.metadata_db)
        con.execute("insert into auditTrail values (9, 'x', 'y', '{}')")
    after = {ext: os.path.getmtime(fake_doc[:-4] + ext) for ext in before}
    assert before == after


def test_cli_extract_pipeline(fake_doc, tmp_path, capsys):
    out = str(tmp_path / "x.pipeline")
    assert doc.main([fake_doc, "--extract", "gc_subtraction", out]) == 0
    assert open(out, encoding="utf-8").read() == PIPE_XML
    assert doc.main([fake_doc]) == 0
    assert "gc_subtraction" in capsys.readouterr().out


@pytest.mark.skipif(not os.path.exists(os.path.join(ROOT, "data", "T1014F", "T1014F.metadata")), reason="no real data")
def test_real_document_has_a_readable_pipeline():
    d = doc.ArivisDocument(os.path.join(ROOT, "data", "T1014F", "T1014F.sis"))
    pipes = d.pipelines()
    assert pipes and any(p["active"] for p in pipes)
    assert any("PythonSegmentationScriptingOperation" in o["type"] for o in doc.pipeline_operations(pipes[0]["xml"]))
