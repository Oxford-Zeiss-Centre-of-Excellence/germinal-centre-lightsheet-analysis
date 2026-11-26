"""Keep the pipelines stored inside arivis documents aligned with the ONE central pipeline.

    pixi run arivis-sync data/T1014F/T1014F.sis data/M434F/M434F.sis           # --check (default): read-only drift report
    pixi run arivis-sync --apply data/M434F/M434F.sis                          # rewrite the stored pipeline (doc must be CLOSED)

Central = the generated bundle adapters/arivis/pipelines/<method>.zpipeline, with its Python Segmenter pointed at the
central script adapters/arivis/scripts/<method>.py (not at a per-document extracted copy), so `git pull` updates every
document at once. The document keeps only what belongs to it: Input ROI FilePath / ImageSetId / PixelSize / PixelType /
ChannelCount / Bounds / FullBounds / Channels (bounds clamped to the document's real image from its .sis header, so
bounds inherited from another document are corrected; custom crops inside the image survive). Everything else - operations, script path, parameter VALUES, Input ROI
scaling - comes from the central pipeline ("central wins"); every replaced value is reported.

--apply safety: refuses while arivis holds the document (.sis locked); copies .metadata to
`<name>.metadata.bak-<timestamp>` first; updates only the pipeline's `metadata` row (arivis's own BEFORE UPDATE trigger
records the old content in metadata_backups, as when arivis saves); appends an audit-trail entry; re-reads and verifies.
"""
import argparse
import datetime
import getpass
import json
import os
import re
import shutil
import socket
import sqlite3
import sys
import zipfile

from . import generate
from .doc import ArivisDocument, pipeline_operations

ROI_TYPE = "arivis.analysis.selection"
PY_TYPE = "arivis.analysis.segmentation.PythonSegmentationScriptingOperation"
DOC_OWNED_ROI_KEYS = ("FilePath", "ImageSetId", "PixelSize", "PixelType", "ChannelCount", "Bounds", "FullBounds", "Channels")
_SETTINGS = re.compile(r'(<operation type-id="([^"]+)"[^>]*>.*?<settings>)(.*?)(</settings>)', re.S)


PARAMS_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "params"))


def sample_params(sis, method="gc_subtraction"):
    """Per-sample overrides: params/<sample>.json -> {"<method>": {"<UI parameter name>": value, ...}} (or a flat dict).
    Only values that differ from the central defaults belong there."""
    sample = os.path.splitext(os.path.basename(sis))[0]
    path = os.path.join(PARAMS_DIR, sample + ".json")
    if not os.path.exists(path):
        return {}, None
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    vals = data.get(method, data)
    return {k: v for k, v in vals.items() if not k.startswith("_")}, path


def apply_overrides(xml, overrides):
    """Set Python Segmenter parameter values (by UI name) in a pipeline XML; unknown names raise."""
    if not overrides:
        return xml

    def fix(m):
        if m.group(2) != PY_TYPE:
            return m.group(0)
        st = json.loads(m.group(3))
        names = {p["Name"] for p in st.get("Parameters") or []}
        bad = sorted(set(overrides) - names)
        if bad:
            raise KeyError("unknown parameter(s) in per-sample file: %s (valid: %s)" % (bad, sorted(names)))
        for p in st["Parameters"]:
            if p["Name"] in overrides:
                p["Value"] = str(overrides[p["Name"]])
        return m.group(1) + json.dumps(st, indent=2) + m.group(4)
    return _SETTINGS.sub(fix, xml)


def central_xml(method="gc_subtraction"):
    """Central pipeline XML (from the generated bundle) with the script path made absolute to the central script."""
    with zipfile.ZipFile(generate.zpipeline_path(method)) as z:
        xml = z.read("pipeline.xml").decode("utf-8")
    script = os.path.abspath(generate.script_path(method))

    def fix(m):
        if m.group(2) != PY_TYPE:
            return m.group(0)
        st = json.loads(m.group(3))
        st["ScripFilePath"] = script
        return m.group(1) + json.dumps(st, indent=2) + m.group(4)
    return _SETTINGS.sub(fix, xml)


def image_extent(d):
    """Full image bounds of document d from its .sis header ({X1..T2}), or None if the .sis is locked/unreadable."""
    try:
        xml = d.header()["xml"]
    except (PermissionError, ValueError):
        return None
    m = re.search(r'<Plane id="1"[^>]*>\s*<Rect x="\d+" y="\d+" width="(\d+)" height="(\d+)"', xml)
    n = len(set(re.findall(r'<Plane id="(\d+)"', xml)))
    if not m:
        return None
    return {"X1": 0, "X2": int(m.group(1)) - 1, "Y1": 0, "Y2": int(m.group(2)) - 1, "Z1": 0, "Z2": n - 1, "T1": 0, "T2": 0}


def _within(b, full):
    return all(full[k] <= b.get(k, -1) for k in ("X1", "Y1", "Z1")) and all(b.get(k, 1 << 40) <= full[k] for k in ("X2", "Y2", "Z2"))


def merge(doc_xml, central, extent=None):
    """Central pipeline, with the document-owned Input ROI keys taken from the document's stored pipeline.
    With `extent` (the document's real image size): FullBounds = extent, and Bounds are kept only if they lie inside
    it (custom crops survive; bounds inherited from another document do not)."""
    doc_roi = dict(next((o["settings"] for o in pipeline_operations(doc_xml) if o["type"] == ROI_TYPE), {}))
    if extent:
        doc_roi["FullBounds"] = dict(extent)
        b = doc_roi.get("Bounds")
        if not isinstance(b, dict) or not _within(b, extent):
            doc_roi["Bounds"] = dict(extent)

    def fix(m):
        if m.group(2) != ROI_TYPE:
            return m.group(0)
        st = json.loads(m.group(3))
        for k in DOC_OWNED_ROI_KEYS:
            if k in doc_roi:
                st[k] = doc_roi[k]
        return m.group(1) + json.dumps(st, separators=(",", ":")) + m.group(4)
    return _SETTINGS.sub(fix, central)


def diff(doc_xml, target_xml):
    """Human-readable list of differences (operation sequence, script path, ROI settings, parameter values)."""
    a, b = pipeline_operations(doc_xml), pipeline_operations(target_xml)
    out = []
    ta, tb = [o["type"].split(".")[-1] for o in a], [o["type"].split(".")[-1] for o in b]
    if ta != tb:
        out.append("operations: %s -> %s" % (ta, tb))
    get = lambda ops, t: next((o for o in ops if o["type"] == t), None)
    ra, rb = get(a, ROI_TYPE), get(b, ROI_TYPE)
    if ra and rb:
        for k in sorted(set(ra["settings"]) | set(rb["settings"])):
            if ra["settings"].get(k) != rb["settings"].get(k):
                out.append("Input ROI %s: %r -> %r" % (k, ra["settings"].get(k), rb["settings"].get(k)))
    pa, pb = get(a, PY_TYPE), get(b, PY_TYPE)
    if pa and pb:
        sa, sb = pa["settings"].get("ScripFilePath"), pb["settings"].get("ScripFilePath")
        if sa != sb:
            out.append("script: %s -> %s" % (sa, sb))
        va, vb = pa.get("parameters") or {}, pb.get("parameters") or {}
        for k in sorted(set(va) | set(vb)):
            if va.get(k) != vb.get(k):
                out.append("parameter %s: %s -> %s" % (k, va.get(k, "<missing>"), vb.get(k, "<removed>")))
    elif pb and not pa:
        out.append("document has no Python Segmenter")
    return out


def _is_locked(path):
    try:
        with open(path, "rb") as f:
            f.read(1)
        return False
    except PermissionError:
        return True


def check(sis, method="gc_subtraction"):
    d = ArivisDocument(sis)
    central = central_xml(method)
    pipes = [p for p in d.pipelines() if p["name"] == method]
    if not pipes:
        return {"document": sis, "status": "missing", "changes": ["no stored pipeline named %r - import the central "
                                                                   ".zpipeline once in arivis" % method]}
    p = pipes[0]
    from gcseg_studio.config import sibling_path
    ypath = sibling_path(sis)
    target = apply_overrides(merge(p["xml"], central, image_extent(d)), {"Config_file": ypath})
    opath = ypath
    ch = diff(p["xml"], target)
    extra = [q for q in d.pipelines() if q["name"] != method]
    return {"document": sis, "status": "in sync" if not ch else "drift", "row_id": p["row_id"], "changes": ch,
            "target_xml": target, "active": p["active"], "params_file": opath,
            "other_pipelines": [(q["row_id"], q["name"]) for q in extra]}


def ensure_config(sis, method="gc_subtraction"):
    """Create/refresh the document's sibling YAML (data shape + file calibration if none stored) and register its
    fingerprint so runs that cannot see their path still find it."""
    from gcseg_studio.config import SampleConfig
    from gcseg_studio.registry import remember
    d = ArivisDocument(sis)
    cfg = SampleConfig.for_data(sis, method)
    try:
        from .sis import SisPlaneReader
        r = SisPlaneReader(sis)
        shape, dtype = r.shape, str(r.dtype)
        ps = d.header()["scopes"][0].get("pixel_size_um", {})
        file_cal = (ps.get("depth", 1.0), ps.get("height", 1.0), ps.get("width", 1.0))
    except (PermissionError, ValueError, OSError):
        return cfg.path                                  # document open in arivis: leave as is
    cfg.set_data(shape, cfg.data.get("calibration_um") or file_cal)
    cfg.save(event="sync", source="arivis-sync")
    remember(cfg.path, shape, dtype, cfg.data["calibration_um"], sis)
    return cfg.path


def apply(sis, method="gc_subtraction", log=print, prune=False):
    ensure_config(sis, method)
    res = check(sis, method)
    todo_prune = prune and res.get("other_pipelines")
    if res["status"] != "drift" and not todo_prune and (res.get("active", True) or res["status"] == "missing"):
        log("%s: %s - nothing to do" % (sis, res["status"]))
        return res
    d = ArivisDocument(sis)
    if _is_locked(d.sis):
        raise RuntimeError("%s is open in arivis - close the document first (arivis holds it exclusively)" % d.sis)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = "%s.bak-%s" % (d.metadata_db, stamp)
    shutil.copy2(d.metadata_db, backup)
    con = sqlite3.connect(d.metadata_db)
    try:
        with con:
            n = con.execute("update metadata set content = ? where id = ? and name = ?",
                            (res["target_xml"].encode("utf-8"), res["row_id"], method)).rowcount
            if n != 1:
                raise RuntimeError("expected to update 1 pipeline row, updated %d" % n)
            if todo_prune:
                for rid, name in res["other_pipelines"]:
                    con.execute("delete from metadata where id = ? and name = ?", (rid, name))   # arivis triggers keep backups
                    res["changes"].append("removed unused pipeline %r" % name)
            if not res.get("active", True) or todo_prune:
                con.execute("update metadata set content = ? where name = 'ActiveAnalysisPipeline_New'",
                            (str(res["row_id"]).encode(),))
            try:
                user = "%s\\%s" % (socket.gethostname(), getpass.getuser())
                now = datetime.datetime.utcnow()
                entry = {"User": user, "Description": "gcseg arivis-sync: pipeline '%s' aligned with central" % method,
                         "Properties": [{"Name": "change", "Value": c} for c in res["changes"][:50]],
                         "ChangedValues": [], "ModificationTime": now.strftime("%Y-%m-%dT%H:%M:%S.%fZ")}
                con.execute("insert into auditTrail (user, modificationTime, json) values (?, ?, ?)",
                            (user, now.strftime("%m/%d/%Y %H:%M:%S"), json.dumps(entry)))
            except sqlite3.OperationalError:
                pass                                    # documents without an audit trail
    finally:
        con.close()
    after = check(sis, method)
    if after["status"] != "in sync" or (prune and after.get("other_pipelines")):
        shutil.copy2(backup, d.metadata_db)
        raise RuntimeError("verification failed after writing - restored %s from %s: %s" % (d.metadata_db, backup, after["changes"]))
    log("%s: updated (%d changes), backup %s" % (sis, len(res["changes"]), backup))
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(prog="arivis-sync", description=__doc__.split("\n")[0])
    ap.add_argument("documents", nargs="+")
    ap.add_argument("--method", default="gc_subtraction")
    ap.add_argument("--apply", action="store_true", help="rewrite drifted stored pipelines (documents must be closed)")
    ap.add_argument("--prune", action="store_true", help="with --apply: delete all other stored pipelines")
    a = ap.parse_args(argv)
    rc = 0
    for sis in a.documents:
        r = check(sis, a.method)
        print("%s: %s%s" % (sis, r["status"].upper(), "  (per-data YAML: %s)" % r["params_file"] if r.get("params_file") else ""))
        for c in r["changes"]:
            print("    " + c)
        for rid, name in r.get("other_pipelines") or []:
            print("    unused pipeline %r (row %d)%s" % (name, rid, " -> will be removed" if a.prune else " (use --apply --prune to remove)"))
        if a.apply and (r["status"] == "drift" or (a.prune and r.get("other_pipelines"))):
            try:
                apply(sis, a.method, prune=a.prune)
            except RuntimeError as e:
                print("    NOT APPLIED: %s" % e)
                rc = 1
        elif r["status"] != "in sync":
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
