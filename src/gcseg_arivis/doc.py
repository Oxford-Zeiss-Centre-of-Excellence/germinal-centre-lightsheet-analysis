"""Read-only access to an arivis Pro 4.4 document WITHOUT arivis running (standard library only).

An arivis document `<name>.sis` comes with SQLite siblings; see docs/formats/arivis.md for the full reference:

    <name>.sis        "Single Image Stack": text/XML header (image structure) + pixel tiles
    <name>.metadata   SQLite: stored analysis PIPELINES (XML), active pipeline, audit trail, tile index, snapshots
    <name>.objects    SQLite: object store (objects, bounds, tags, features, geometry/mesh blobs)
    <name>.cache      SQLite: cached feature values

    pixi run arivis-inspect data/M434F/M434F.sis                 # summary
    pixi run arivis-inspect data/M434F/M434F.sis --json          # machine-readable (for agents)
    pixi run arivis-inspect data/M434F/M434F.sis --extract gc_subtraction out.pipeline

Everything is opened read-only (SQLite `mode=ro`); nothing here ever writes to an arivis document.
"""
import argparse
import json
import os
import re
import sqlite3
import sys
import xml.etree.ElementTree as ET

ACTIVE_PIPELINE_KEY = "ActiveAnalysisPipeline_New"
PIPELINE_TAG = "AnalysisPipeline"


def _ro(path):
    uri = "file:%s?mode=ro" % os.path.abspath(path).replace("\\", "/")
    return sqlite3.connect(uri, uri=True)


def _text(blob):
    if blob is None:
        return None
    if isinstance(blob, bytes):
        return blob.decode("utf-8", "replace")
    return str(blob)


class ArivisDocument(object):
    """Paths + readers for one arivis document. `path` may be the .sis or any sibling."""

    def __init__(self, path):
        base = os.path.splitext(os.path.abspath(path))[0]
        self.name = os.path.basename(base)
        self.sis = base + ".sis"
        self.metadata_db = base + ".metadata"
        self.objects_db = base + ".objects"
        self.cache_db = base + ".cache"
        if not os.path.exists(self.sis):
            raise FileNotFoundError(self.sis)

    # ---------------------------------------------------------------- .sis header (image structure)
    def header(self):
        """Parse the .sis text header: {'sis_version', 'header_bytes', 'xml', 'scopes': [...]}."""
        with open(self.sis, "rb") as f:
            start = f.read(256)
            m = re.search(rb"Header\s*=\s*(\d+)", start)
            if not m or not start.startswith(b"#Single Image Stack"):
                raise ValueError("%s is not an arivis 'Single Image Stack' file" % self.sis)
            n = int(m.group(1))
            f.seek(0)
            raw = f.read(n + 4096).decode("utf-8", "replace")
        ver = re.search(r"SISVersion\s*=\s*([0-9.]+)", raw)
        i0, i1 = raw.find("<Header>"), raw.find("</Header>")
        xml = raw[i0:i1 + len("</Header>")] if i0 >= 0 and i1 > i0 else ""
        out = {"sis_version": ver.group(1) if ver else None, "header_bytes": n, "scopes": []}
        if xml:
            root = ET.fromstring(xml)
            ts = root.find("TimeStamps")
            if ts is not None:
                out["created"], out["modified"] = ts.get("created"), ts.get("modified")
            for sc in root.iter("Scope"):
                md = sc.find("MetaData")
                d = {"id": sc.get("id"), "name": sc.get("visibleName") or sc.get("name")}
                if md is not None:
                    ps = md.find("PixelSize")
                    if ps is not None:
                        d["pixel_size_um"] = {k: float(ps.get(k)) for k in ("width", "height", "depth") if ps.get(k)}
                    pt = md.find("PixelType")
                    if pt is not None:
                        d["pixel_type"] = pt.get("value") or (pt.text or "").strip()
                    rect = md.find("Rect")
                    if rect is not None:
                        d["rect"] = dict(rect.attrib)
                chans = sc.findall(".//Channel")
                if chans:
                    d["channels"] = [dict(c.attrib) for c in chans]
                planes = sc.findall(".//Plane")
                if planes:
                    d["n_planes"] = len(planes)
                out["scopes"].append(d)
        out["xml"] = xml
        return out

    # ---------------------------------------------------------------- .metadata: pipelines, audit trail
    def pipelines(self):
        """All analysis pipelines stored in the document: [{'row_id','name','revision','active','xml'}]."""
        con = _ro(self.metadata_db)
        try:
            rows = con.execute("select id, name, revision, content from metadata").fetchall()
        finally:
            con.close()
        active_id = None
        for rid, name, rev, content in rows:
            if name == ACTIVE_PIPELINE_KEY:
                try:
                    active_id = int(_text(content).strip())
                except (TypeError, ValueError):
                    pass
        out = []
        for rid, name, rev, content in rows:
            t = _text(content)
            if t and "<pipeline" in t[:400]:
                out.append({"row_id": rid, "name": name, "revision": rev, "active": rid == active_id, "xml": t})
        return out

    def audit_trail(self):
        con = _ro(self.metadata_db)
        try:
            rows = con.execute("select id, user, modificationTime, json from auditTrail order by id").fetchall()
        except sqlite3.OperationalError:            # new documents have no audit trail yet
            rows = []
        finally:
            con.close()
        out = []
        for rid, user, when, js in rows:
            try:
                d = json.loads(js)
            except (TypeError, ValueError):
                d = {"raw": js}
            out.append({"id": rid, "user": user, "time": when, "description": d.get("Description"), "detail": d})
        return out

    def tiles(self):
        """Tile index summary from .metadata (where each tile of the .sis lives)."""
        con = _ro(self.metadata_db)
        try:
            n, planes, chans, size = con.execute(
                "select count(*), count(distinct plane_id), count(distinct channel_id), sum(size) "
                "from versioned_tile_descriptors where is_current = 1").fetchone()
            comp = dict(con.execute("select compression, count(*) from versioned_tile_descriptors "
                                    "where is_current = 1 group by compression").fetchall())
        finally:
            con.close()
        return {"tiles": n, "planes": planes, "channels": chans, "bytes": size, "compression_codes": comp}

    # ---------------------------------------------------------------- .objects: object store
    def tags(self):
        con = _ro(self.objects_db)
        try:
            return [{"id": i, "name": n, "scope": s, "n_objects": c} for i, n, s, c in con.execute(
                "select t.Id, t.Name, t.Scope_Id, count(o.Object_Id) from Tags t "
                "left join Objects2Tags o on o.Tag_Id = t.Id group by t.Id order by t.Id")]
        finally:
            con.close()

    def objects(self, tag=None, with_features=True):
        """Objects with bounding boxes (voxels, inclusive), tags and numeric features. Geometry blobs are not decoded."""
        con = _ro(self.objects_db)
        try:
            q = ("select o.Id, o.Name, o.Bounds_X1, o.Bounds_X2, o.Bounds_Y1, o.Bounds_Y2, o.Bounds_Z1, o.Bounds_Z2, "
                 "o.Bounds_T1, o.Bounds_T2 from Objects o")
            args = ()
            if tag is not None:
                q += " join Objects2Tags ot on ot.Object_Id = o.Id join Tags t on t.Id = ot.Tag_Id where t.Name = ?"
                args = (tag,)
            objs = {}
            for r in con.execute(q, args):
                objs[r[0]] = {"id": r[0], "name": r[1], "bbox_xyz": [[r[2], r[3]], [r[4], r[5]], [r[6], r[7]]],
                              "t": [r[8], r[9]], "tags": [], "features": {}}
            for oid, tname in con.execute("select ot.Object_Id, t.Name from Objects2Tags ot join Tags t on t.Id = ot.Tag_Id"):
                if oid in objs:
                    objs[oid]["tags"].append(tname)
            if with_features:
                for oid, ident, name, unit, val in con.execute(
                        "select d.Object_Id, v.Identifier, v.Name, v.Unit, d.Value from Features_Double d "
                        "join FeatureValues v on v.Id = d.Info_Id"):
                    if oid in objs:
                        key = name or ident
                        objs[oid]["features"][key + (" [%s]" % unit if unit else "")] = val
            return list(objs.values())
        finally:
            con.close()

    # ---------------------------------------------------------------- summaries
    def summary(self):
        try:
            h = self.header()
            h.pop("xml", None)
        except PermissionError:
            # arivis opens the .sis exclusively while the document is open; the SQLite siblings stay readable
            h = {"sis_version": None, "header_bytes": None, "scopes": [],
                 "error": "the .sis is locked (document open in arivis); header unavailable"}
        pipes = [dict(p, operations=pipeline_operations(p["xml"])) for p in self.pipelines()]
        for p in pipes:
            p.pop("xml")
        out = {"document": self.sis, "header": h, "pipelines": pipes, "audit_trail": self.audit_trail()}
        try:
            out["tiles"] = self.tiles()
        except sqlite3.Error as e:
            out["tiles"] = {"error": str(e)}
        try:
            out["object_tags"] = self.tags()
            out["n_objects"] = sum(t["n_objects"] for t in out["object_tags"])
        except sqlite3.Error as e:
            out["object_tags"] = {"error": str(e)}
        return out


def pipeline_operations(xml):
    """[{type, id, name, settings(dict), inputs, parameters?}] for a pipeline XML (as stored or exported by arivis)."""
    ops = []
    for m in re.finditer(r'<operation\s+type-id="([^"]+)"\s+id="([^"]+)"(?:\s+name="([^"]*)")?.*?</operation>', xml, re.S):
        body = m.group(0)
        st = re.search(r"<settings>(.*?)</settings>", body, re.S)
        settings = {}
        if st:
            try:
                settings = json.loads(st.group(1))
            except ValueError:
                settings = {"raw": st.group(1)[:500]}
        ins = re.search(r"<inputs>(.*?)</inputs>", body, re.S)
        op = {"type": m.group(1), "id": m.group(2), "name": m.group(3), "settings": settings,
              "inputs": json.loads(ins.group(1)) if ins else None}
        if isinstance(settings, dict) and isinstance(settings.get("Parameters"), list):
            op["parameters"] = {p.get("Name"): p.get("Value") for p in settings["Parameters"]}
        ops.append(op)
    return ops


def _print_summary(s):
    h = s["header"]
    print("document: %s  (SIS %s, header %s bytes)" % (s["document"], h.get("sis_version"), h.get("header_bytes")))
    if h.get("error"):
        print("  NOTE:", h["error"])
    for sc in h["scopes"]:
        print("  image set %s %r: pixel size %s um, type %s, %s planes, %d channels" % (
            sc.get("id"), sc.get("name"), sc.get("pixel_size_um"), sc.get("pixel_type"), sc.get("n_planes", "?"),
            len(sc.get("channels", []))))
    t = s.get("tiles", {})
    if "tiles" in t:
        print("  tiles: %d current (%d planes x %d channels, %.1f GB, compression %s)" % (
            t["tiles"], t["planes"], t["channels"], (t["bytes"] or 0) / 1e9, t["compression_codes"]))
    print("pipelines (%d):" % len(s["pipelines"]))
    for p in s["pipelines"]:
        print("  %s %r (row %d, rev %s)" % ("*" if p["active"] else "-", p["name"], p["row_id"], p["revision"]))
        for op in p["operations"]:
            extra = ""
            st = op["settings"] if isinstance(op["settings"], dict) else {}
            if op["type"] == "arivis.analysis.selection":
                extra = "scaling %s, bounds %s, crop %s" % (st.get("Scaling"), st.get("Bounds"), st.get("CropInputData"))
            elif "Python" in op["type"]:
                changed = {k: v for k, v in (op.get("parameters") or {}).items()}
                extra = "script %s; %d parameters" % (st.get("ScripFilePath"), len(changed))
            print("      %-55s %-40s %s" % (op["type"], op["name"] or "", extra))
    print("objects: %s in tags %s" % (s.get("n_objects"), [(t["name"], t["n_objects"]) for t in s["object_tags"]]
                                      if isinstance(s.get("object_tags"), list) else s.get("object_tags")))
    print("audit trail (%d entries), last 5:" % len(s["audit_trail"]))
    for a in s["audit_trail"][-5:]:
        print("   %s  %-28s %s" % (a["time"], a["user"], a["description"]))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="arivis-inspect", description=__doc__.split("\n")[0])
    ap.add_argument("document", help=".sis (or sibling) of an arivis document")
    ap.add_argument("--json", action="store_true", help="full machine-readable summary")
    ap.add_argument("--objects", metavar="TAG", nargs="?", const="", help="list objects (optionally of one tag) as JSON")
    ap.add_argument("--extract", nargs=2, metavar=("PIPELINE", "OUT"), help="write a stored pipeline's XML to OUT")
    a = ap.parse_args(argv)
    d = ArivisDocument(a.document)
    if a.extract:
        name, out = a.extract
        hit = [p for p in d.pipelines() if p["name"] == name]
        if not hit:
            raise SystemExit("no pipeline %r; stored: %s" % (name, [p["name"] for p in d.pipelines()]))
        with open(out, "w", encoding="utf-8", newline="") as f:
            f.write(hit[0]["xml"])
        print("wrote", out)
        return 0
    if a.objects is not None:
        json.dump(d.objects(a.objects or None), sys.stdout, indent=1)
        return 0
    s = d.summary()
    if a.json:
        json.dump(s, sys.stdout, indent=1, default=str)
    else:
        _print_summary(s)
    return 0


if __name__ == "__main__":
    sys.exit(main())
