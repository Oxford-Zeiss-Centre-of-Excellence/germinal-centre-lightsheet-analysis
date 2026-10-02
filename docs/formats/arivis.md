# arivis Pro 4.4 document format (reverse-engineered, read-only)

Status: **observed on arivis Pro 4.4.0 (build 25505)** with documents created by importing ImageJ TIFFs. Nothing here
is an official specification; every statement is something we read from real files. Fields marked *unconfirmed* are
guesses. Reader: [`src/gcseg_arivis/doc.py`](../../src/gcseg_arivis/doc.py), tests:
[`tests/adapters_arivis/test_doc_reader.py`](../../tests/adapters_arivis/test_doc_reader.py).

```
pixi run arivis-inspect data/<sample>/<sample>.sis           # summary (works while arivis is closed or open)
pixi run arivis-inspect data/<sample>/<sample>.sis --json    # everything, machine-readable
pixi run arivis-inspect <doc.sis> --extract <pipeline> out.pipeline
pixi run arivis-inspect <doc.sis> --objects ["<tag>"]        # object store as JSON
```

**Never write to these files.** arivis keeps them consistent with each other (revisions, snapshots, journals). While a
document is open, arivis holds the `.sis` **exclusively** (even reads fail); the SQLite files stay readable.

## Files of one document

| File | Format | Holds |
|---|---|---|
| `<name>.sis` | arivis "Single Image Stack" | text + XML header (image structure), then pixel tiles |
| `<name>.metadata` | SQLite 3 | **analysis pipelines (XML)**, active pipeline, **audit trail**, tile index, snapshots |
| `<name>.objects` | SQLite 3 | object store: objects, bounds, tags, features, geometry + mesh blobs, undo history |
| `<name>.cache` | SQLite 3 | cached feature values |
| `*.3dcache`, `*-shm`, `*-wal`, `*-journal` | caches / SQLite journals | ignore; never copy while the document is open |

Importing a `.zpipeline` extracts its bundle next to the `.sis` (`<name>/<pipeline>/operation-2/...`). Scaled Input ROI
runs create `<name>-Input ROI (n).sis` copies in the "Folder for new analysis documents" (see
[arivis_gotchas.md](../arivis_gotchas.md) section 11).

## `.sis`

```
#Single Image Stack
Header = 0000000000000214451          <- length of the header block in bytes (19 digits)
{
             SISVersion = 3.7
<Header> ... XML ... </Header>
}
<binary tiles ...>
```

Header XML elements seen: `TimeStamps(created, modified)`, `MaximumPlaneId`, `Revision`, `Scopes/Scope` (one per image
set; `visibleName` = source file, `MetaData/PixelSize width/height/depth` in um, `PixelType`, `Rect`), `Channels/Channel`,
`ColorSettings`, `Plane(id, index, zoomLevel)` (1-based `id`, 0-based `index`), `Tiles(width, height, tileNumX,
tileNumY)`, `CompressionCodes/Compression(id, name)` (codec 1 = `compression/gzip`), `SplitterFile`, `Ticks`.

**Pixel tiles (decoded, bit-exact; reader [`src/gcseg_arivis/sis.py`](../../src/gcseg_arivis/sis.py)).** Per plane
(`plane_id` = z + 1) and channel (`channel_id`), the header's `<Plane zoomLevel=Z><Rect width=W height=H/><Tiles width=TW
height=TH .../></Plane>` and the `.metadata` tile index give the records (`tile_index` 0..), each one gzip stream at
byte `position` of the `.sis`, dtype from `<PixelType name>` (little endian). **Every record has the same length,
3/4 x TW x TH values; edge tiles are padded to the full tile size.** The plane is a lossless pyramid:

| Records (in order) | Content |
|---|---|
| level 0 tiles (`ceil(W/TW) x ceil(H/TH)`, row-major) | each padded tile's **odd rows** (all columns), then its **even rows' odd columns** |
| level 1 .. Z-1 tiles (only if Z >= 2) | same split, on the half-, quarter-, ... resolution image (level L+1 = level L at even rows and even columns) |
| coarsest level Z, one record per tile row of level Z-1 | the even/even pixels of that row's tiles: half-size padded blocks (TH/2 x TW/2), tile by tile |

Pixels are stored exactly once; the even/even subsample of every level *is* the next level, so all pyramid levels
(decimation, not averaging) come for free. Record count = sum of tiles over levels 0..Z-1 + tile rows of level Z-1,
e.g. 2160 x 2560 with 720 x 640 tiles, Z = 1: 12 + 4 = 16; 4500 x 4100 with 750 x 514 tiles, Z = 2: 48 + 12 + 4 = 64.
Tile size and Z are chosen by arivis per image. Confirmed pixel types: `unsigned char`, `unsigned short`, `float`.
Verified bit-exact on position-encoded probes (uint8/uint16/float32, 2-4 channels, 1500 x 1300 .. 4500 x 4100,
`tools/make_sis_probes.py`, `tests/adapters_arivis/test_sis_reader.py`) and on planes of a real 40 GB document;
~0.16 s per 2160 x 2560 plane.

**Stale offsets.** arivis can leave an index entry pointing at old bytes (seen: zero padding right after the header)
after rewriting the tile elsewhere, typically at the end of the file. The reader falls back to the unreferenced gzip
stream of exactly the recorded `size`. Seen in both the probe and a real document.

## `.metadata` (SQLite)

| Table | Content |
|---|---|
| `metadata(id, left, top, right, bottom, scope, firstPlane, lastPlane, firstTick, lastTick, channel, name, content BLOB, revision)` | key/value store. **Each saved pipeline is one row: `name` = pipeline name, `content` = full pipeline XML** (same format as an exported `.pipeline`). Row `name='ActiveAnalysisPipeline_New'`: `content` = row id of the active pipeline. Row `SourceDimensions`: JSON. |
| `metadata_tags(id, tag, owner, revision)` | tags for `metadata` rows (`AnalysisPipeline`, `ActiveAnalysisPipeline_New`, `ImportMetadata`, ...) |
| `auditTrail(id, user, modificationTime, json)` | provenance log: one JSON per user action (`Description` e.g. "Saved Pipeline(s)", "Delete analysis pipeline", "Change Color Range"; `ChangedValues`, `Properties`) |
| `versioned_tile_descriptors(id, plane_id, tile_index, revision, channel_id, position, size, compression, is_current, belongs_to_saved_state)` | **tile index**: where each tile lives in the `.sis` (byte offset + length), per plane/channel/revision |
| `snapshot_infos`, `tile_snapshot_associations`, `metadata_backups`, `*_snapshot_associations`, `auditTrailBackups*` | snapshot / undo machinery |
| `file_information(key, value)` | schema versions (`snapshot_major_version`=2, `metadata_major_version`=1) |

Practical consequences: an agent can list, diff and extract every pipeline of a document, and read who changed what and
when, **without arivis**. The stored pipeline keeps the Input ROI `Bounds` of the document it was created on (a bundle
built on T1014F carries `Z2=1363` into M434F) - check this when reusing pipelines across documents.

## `.objects` (SQLite)

| Table | Content |
|---|---|
| `Objects(Id, Name, Bounds_X1..X2, Bounds_Y1..Y2, Bounds_Z1..Z2, Bounds_T1..T2, Color, Scope_Id, ...)` | one row per stored object; bounds in voxels, inclusive |
| `Tags(Id, Name, Scope_Id, Data)`, `Objects2Tags(Object_Id, Tag_Id)` | object tags (= pipeline output names, e.g. "Python Segmenter - GC subtraction") |
| `Features(Id, Identifier, FactoryId, Name, Parameter)`, `FeatureValues(Id, Identifier, Name, Unit, Type, Feature_Id)`, `Features_Double/Int32/Int64/String(Id, Value, Info_Id, Object_Id)` | feature values per object |
| `Geometries(Id, Bounds_*, Data BLOB, Object_Id, Type_Id)` | object shape; **blob encoding undocumented** |
| `Meshes(Id, Data, Transformation, Materials, Metadata, Flags)` | 3D meshes (blobs) |
| `Parent2Children`, `StyleRules`, `ObjectStyles`, `TrackLayouts`, `TraceLayouts` | hierarchy, display, tracks/traces |
| `RestorePoint_*` | undo/restore history |
| `__arivis__(Id, Version, Application)`, `__revisions__`, `Settings` | store version (2.7 for arivis Pro 4.4.0) |

Objects created by a pipeline land here only through a **Store Objects** operation and only while not undone; the
analysis results otherwise live in the (temporary) analysis store. For exact segmentations use the label volume each
gcseg run saves (`runs/<time>_<method>/labels.tif` + `run.json`) instead of decoding geometry blobs.

## `.zpipeline` (pipeline bundle)

Zip: `pipeline.spec` (JSON: name, operations whose file properties point into the bundle, e.g.
`"path": "zpipeline:operation-2\\gc_subtraction.py", "property": "ScripFilePath"`), `pipeline.xml`, and
`operation-<n>/` folders with the referenced files. arivis exports may contain the same zip entry twice; "include entire
folder" additionally adds the script folder's `__pycache__`. See [arivis_pixi_setup.md](../arivis_pixi_setup.md) and
[arivis_gotchas.md](../arivis_gotchas.md) for the Python Segmenter settings (`ScripFilePath`, `Parameters` list).

## Open questions

- Writing: how arivis allocates/updates offsets, snapshots and `belongs_to_saved_state` (needed for a writer).
- `Geometries.Data` and `Meshes.Data` encodings.
- Meaning of `metadata.scope/firstPlane/...` for non-pipeline rows; `Objects.Scope_Id` vs image sets.
