"""Pixel reader for arivis "Single Image Stack" (.sis) planes - read-only, standard library + numpy.

Layout (reverse-engineered on arivis Pro 4.4 / SIS 3.7 with a position-encoded probe; see docs/formats/arivis.md):

* The header `<Plane>` gives `<Rect width W height H>` and `<Tiles width TW height TH tileNumX NX tileNumY NY>`.
* `<name>.metadata` table `versioned_tile_descriptors` lists, per (plane_id = z + 1, channel_id), NX*NY + NY records
  (`tile_index` 0..), each a gzip stream at byte `position` of the .sis; stored as the header's <PixelType> (little endian).
* Records 0 .. NX*NY-1 = full-resolution tiles (row-major over the tile grid). Each holds the 3/4 of its tile that is NOT
  in the half-resolution image: first the odd rows (all columns), then the odd columns of the even rows.
* Records NX*NY .. NX*NY+NY-1 = the half-resolution image (pixels at even y and even x), one record per tile row; inside
  it the tiles' half-res blocks follow each other (tile by tile, row-major within a tile).
Edge tiles: tiles are clipped to the image (`Rect`); the half-res strips cover ceil(W/2) x ceil(rows/2).
"""
import gzip
import re

import numpy as np

from .arivis_doc import ArivisDocument, _ro

GZIP_MAGIC = bytes([0x1F, 0x8B, 0x08])

# header <PixelType name="..."/> -> numpy dtype (little endian). "unsigned short" is confirmed; the others are the
# natural C names and are confirmed only once a probe of that type has been decoded (see tests/adapters_arivis).
PIXEL_TYPES = {
    "unsigned char": "u1", "unsigned short": "<u2", "short": "<i2", "unsigned int": "<u4", "int": "<i4",
    "float": "<f4", "double": "<f8",
}


class SisPlaneReader(object):
    def __init__(self, path):
        self.doc = ArivisDocument(path)
        xml = self.doc.header()["xml"]
        zl = re.search(r'<Plane id="1"[^>]*zoomLevel="(\d+)"', xml)
        self.zoom_levels = int(zl.group(1)) if zl else 1
        m = re.search(r'<Plane id="1"[^>]*>\s*<Rect x="(\d+)" y="(\d+)" width="(\d+)" height="(\d+)"\s*/>\s*'
                      r'<Tiles width="(\d+)" height="(\d+)" tileNumX="(\d+)" tileNumY="(\d+)"', xml)
        if not m:
            raise ValueError("no <Plane>/<Rect>/<Tiles> in %s" % self.doc.sis)
        _x0, _y0, self.width, self.height, self.tw, self.th, self.nx, self.ny = map(int, m.groups())
        pt = re.search(r'<PixelType name="([^"]+)"', xml)
        self.pixel_type = pt.group(1) if pt else "unsigned short"
        if self.pixel_type not in PIXEL_TYPES:
            raise ValueError("unsupported .sis PixelType %r (known: %s)" % (self.pixel_type, sorted(PIXEL_TYPES)))
        self.dtype = np.dtype(PIXEL_TYPES[self.pixel_type])
        self.n_planes = len(re.findall(r"<Plane id=", xml)) // 2 or len(re.findall(r"<Plane id=", xml))
        con = _ro(self.doc.metadata_db)
        try:
            rows = con.execute("select plane_id, channel_id, tile_index, position, size from versioned_tile_descriptors "
                               "where is_current = 1").fetchall()
        finally:
            con.close()
        self.index = {(p, c, t): (pos, size) for p, c, t, pos, size in rows}
        self._orphans, self._pos_set, self.relocations = None, None, []
        self.channels = sorted({c for _p, c, _t in self.index})
        self.planes = sorted({p for p, _c, _t in self.index})

    @property
    def shape(self):
        """(z, c, y, x) of the stored image set."""
        return (len(self.planes), len(self.channels), self.height, self.width)

    def _record(self, f, plane_id, channel, tile_index):
        pos, size = self.index[(plane_id, channel, tile_index)]
        f.seek(pos)
        raw = f.read(size)
        if raw[:3] != GZIP_MAGIC:
            raw = self._relocated(f, pos, size)
        return np.frombuffer(gzip.decompress(raw), self.dtype)

    def _relocated(self, f, pos, size):
        """Seen once (arivis 4.4): an index entry kept a stale offset (pointing into zero padding after the header) while
        the tile was rewritten elsewhere. Find an unreferenced gzip stream of exactly `size` bytes: tail of file first,
        then a full scan (once, cached)."""
        f.seek(0, 2)
        end = f.tell()
        f.seek(end - size)
        tail = f.read(size)
        if tail[:3] == GZIP_MAGIC and (end - size) not in self._positions():
            self.relocations.append((pos, end - size))
            return tail
        if self._orphans is None:
            f.seek(0)
            data = f.read()
            used = self._positions()
            self._orphans = {}
            i = data.find(GZIP_MAGIC)
            while i != -1:
                if i not in used:
                    self._orphans[i] = data
                i = data.find(GZIP_MAGIC, i + 1)
        for start, data in self._orphans.items():
            cand = data[start:start + size]
            try:
                gzip.decompress(cand)
            except (OSError, EOFError):
                continue
            self.relocations.append((pos, start))
            return cand
        raise IOError("record at %d (size %d) is not gzip and no unreferenced stream of that size exists" % (pos, size))

    def _positions(self):
        if self._pos_set is None:
            self._pos_set = {p for p, _s in self.index.values()}
        return self._pos_set

    def level_shapes(self):
        """(height, width) of pyramid level 0 (full) .. zoom_levels (coarsest)."""
        shapes = [(self.height, self.width)]
        for _ in range(self.zoom_levels):
            h, w = shapes[-1]
            shapes.append(((h + 1) // 2, (w + 1) // 2))
        return shapes

    def read_levels(self, z, channel):
        """All pyramid levels of plane z: [level0 (full res), level1 (1/2), ..., level zoom_levels (coarsest)].

        Storage (all records the same size, edge tiles padded to the full tile):
          for L in 0..zoom_levels-1: level-L image tiled TW x TH (row-major); each record = the padded tile's odd rows
          (all columns) followed by its even rows' odd columns. The even/even pixels are level L+1.
          then: the coarsest level, one record per tile row of level zoom_levels-1, each the half-size padded blocks of
          that row's tiles, tile by tile.
        """
        TW, TH = self.tw, self.th
        shapes = self.level_shapes()
        grids = [(-(-w // TW), -(-h // TH)) for h, w in shapes[:-1]]          # (nx, ny) per tiled level
        dt = self.dtype.newbyteorder("=")
        pid = z + 1
        with open(self.doc.sis, "rb") as f:
            k = sum(nx * ny for nx, ny in grids)                              # first coarse-strip record
            nx, ny = grids[-1]
            coarse = np.zeros((ny * TH // 2, nx * TW // 2), dt)
            hb, wb = TH // 2, TW // 2
            for ty in range(ny):
                strip = self._record(f, pid, channel, k + ty)
                for tx in range(nx):
                    blk = strip[tx * hb * wb:(tx + 1) * hb * wb]
                    coarse[ty * hb:(ty + 1) * hb, tx * wb:(tx + 1) * wb] = blk.reshape(hb, wb)
            levels = [None] * (len(shapes))
            levels[-1] = coarse[:shapes[-1][0], :shapes[-1][1]]
            # rebuild tiled levels from coarse to fine
            first = [0]
            for nx_, ny_ in grids:
                first.append(first[-1] + nx_ * ny_)
            for L in range(len(grids) - 1, -1, -1):
                nx, ny = grids[L]
                canvas = np.zeros((ny * TH, nx * TW), dt)
                below = levels[L + 1]
                canvas[0:below.shape[0] * 2:2, 0:below.shape[1] * 2:2] = below
                for ty in range(ny):
                    for tx in range(nx):
                        rec = self._record(f, pid, channel, first[L] + ty * nx + tx)
                        y0, x0 = ty * TH, tx * TW
                        a = (TH // 2) * TW
                        canvas[y0 + 1:y0 + TH:2, x0:x0 + TW] = rec[:a].reshape(TH // 2, TW)
                        canvas[y0:y0 + TH:2, x0 + 1:x0 + TW:2] = rec[a:a + (TH // 2) * (TW // 2)].reshape(TH // 2, TW // 2)
                levels[L] = canvas[:shapes[L][0], :shapes[L][1]]
        return levels

    def read_plane(self, z, channel):
        """Full-resolution plane z (0-based) of `channel` as a (height, width) array of the document's pixel type."""
        return self.read_levels(z, channel)[0]
