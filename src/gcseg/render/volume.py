"""Rotating 3D renderings of a run as GIFs (pyvista / VTK, offscreen; on Linux without a display VTK uses EGL).

The camera orbits the LONGEST physical axis of the tissue's bounding box (of the labels without a volume), which
stays vertical on screen; frame 0 looks down the shortest axis (for these flat light-sheet samples: the XY view).
An XYZ triad (lower left) shows the data axes; the title gives the box size in mm.

    volume          GC (green) channel, volume rendering
    surfaces        each connected component (label) as its own coloured surface, inside the volume rendering
    surfaces-only   the surfaces without the volume

The volume is block-averaged to about `vol_px` voxels along the longest axis and the labels sampled to about
`lab_px` (nearest) before the surface extraction (vtkSurfaceNets3D), which keeps a 600-object run to seconds.
"""
import math
import os

import numpy as np

MODES = ("volume", "surfaces", "surfaces-only")


def _factors(shape, voxel_um, target_px):
    """Per-axis integer binning so the longest physical extent spans about target_px voxels of ~isotropic size."""
    ext = [n * v for n, v in zip(shape, voxel_um)]
    want = max(ext) / float(target_px)
    return tuple(max(1, int(round(want / v))) for v in voxel_um)


def _image(arr, voxel_um, name):
    import pyvista as pv
    img = pv.ImageData(dimensions=arr.shape[::-1], spacing=tuple(voxel_um[::-1]))     # x, y, z
    img.point_data[name] = np.ascontiguousarray(arr).ravel(order="C")             # (z, y, x) C order = x fastest
    return img


def green_volume(vol, voxel_um, target_px):
    """Block-mean binned, contrast-normalised uint8 volume (0 = outside tissue, 1..255 = tissue dim..bright), its
    voxel size and the tissue bounding box (physical, x y z order: (lo, hi))."""
    from ..ops import bin_block
    f = _factors(vol.shape, voxel_um, target_px)
    v = bin_block(vol, f) if f != (1, 1, 1) else vol.astype(np.float32)
    vox = tuple(a * b for a, b in zip(voxel_um, f))
    sample = v[:: max(1, v.shape[0] // 64)]
    bg = np.percentile(sample, 30)                                                  # out-of-tissue level
    thr = bg + 0.25 * (np.percentile(sample, 99.5) - bg)
    tissue = sample[sample > thr]
    hi = np.percentile(tissue, 99.95) if tissue.size else np.percentile(sample, 99.95)
    v8 = (1 + np.clip((v - thr) / max(hi - thr, 1e-6), 0, 1) * 254).astype(np.uint8)
    v8[v <= thr] = 0
    return v8, vox, _bbox(v8 > 0, vox)


def _bbox(mask, voxel_um):
    """Physical bounding box ((x0, y0, z0), (x1, y1, z1)) of a (z, y, x) mask; the whole grid if it is empty."""
    if not mask.any():
        return np.zeros(3), np.array([n * v for n, v in zip(mask.shape, voxel_um)])[::-1]
    lo, hi = [], []
    for ax in range(3):
        n = mask.sum(axis=tuple(i for i in range(3) if i != ax))
        idx = np.nonzero(n > 0.002 * n.max())[0]                                    # ignore stray specks
        lo.append(idx[0] * voxel_um[ax])
        hi.append((idx[-1] + 1) * voxel_um[ax])
    return np.array(lo[::-1]), np.array(hi[::-1])


def surfaces(labels, voxel_um, target_px, lut):
    """One PolyData with all object surfaces, per-cell RGB colour of its label."""
    f = _factors(labels.shape, voxel_um, target_px)
    lab = labels[f[0] // 2::f[0], f[1] // 2::f[1], f[2] // 2::f[2]] if f != (1, 1, 1) else labels
    vox = tuple(a * b for a, b in zip(voxel_um, f))
    img = _image(lab.astype(np.int32), vox, "labels")
    img.origin = tuple((b // 2) * v0 for b, v0 in zip(f[::-1], voxel_um[::-1]))
    mesh = img.contour_labels(boundary_style="external", smoothing=True, smoothing_iterations=12,
                              output_mesh_type="triangles")
    if mesh.n_cells:
        ids = np.asarray(mesh.cell_data["boundary_labels"])
        ids = (ids[:, 0] if ids.ndim == 2 else ids).astype(int)                      # [label, 0] or just label
        mesh.cell_data["rgb"] = (lut[np.clip(ids, 0, len(lut) - 1)] * 255).astype(np.uint8)
    return mesh


def _orbit(extent_xyz, center, n_frames, aspect):
    """(position, focal, view_up, parallel_scale) per frame, orbiting the longest axis (vertical on screen)."""
    ext = np.asarray(extent_xyz, float)
    a = int(np.argmax(ext))
    s = int(np.argmin(np.where(np.arange(3) == a, np.inf, ext)))
    axis, u = np.eye(3)[a], np.eye(3)[s]
    w = np.cross(axis, u)
    others = [ext[i] for i in range(3) if i != a]
    scale = 1.06 * max(ext[a] / 2.0, math.hypot(*others) / 2.0 / aspect)         # fits every angle
    dist = 4.0 * float(np.linalg.norm(ext))
    out = []
    for k in range(n_frames):
        t = 2 * math.pi * k / n_frames
        d = math.cos(t) * u + math.sin(t) * w                                          # camera direction from centre
        out.append((tuple(center + dist * d), tuple(center), tuple(axis), scale))   # axis = screen up
    return out


# always in the palette: small but important colours (axis triad, white text) would otherwise be lost to the greens
_FIXED = [(255, 255, 255), (0, 0, 0), (128, 128, 128)] + [
    tuple(int(k * c) for c in rgb) for rgb in ((255, 0, 0), (0, 255, 0), (40, 80, 255), (255, 255, 0))
    for k in (1.0, 0.75, 0.5)]


def _gif_frame(im):
    """Palette image: median-cut colours of this frame plus _FIXED, nearest mapping without dither."""
    from PIL import Image
    pal = im.quantize(256 - len(_FIXED), method=Image.Quantize.MEDIANCUT).getpalette()[:3 * (256 - len(_FIXED))]
    pal = pal + [c for rgb in _FIXED for c in rgb]
    ref = Image.new("P", (1, 1))
    ref.putpalette(pal)
    return im.quantize(palette=ref, dither=Image.Dither.NONE)


def render_gif(vol, labels, voxel_um, path, mode="volume", n_frames=72, size=(600, 900), fps=15, title="",
               vol_px=480, lab_px=900, log=None):
    """Write one rotating GIF. vol, labels: (z, y, x) on the same grid with voxel_um (z, y, x)."""
    import pyvista as pv
    from matplotlib.colors import LinearSegmentedColormap
    from PIL import Image
    from .ortho import label_colors
    if mode not in MODES:
        raise ValueError("mode %r not in %s" % (mode, MODES))
    pv.OFF_SCREEN = True
    p = pv.Plotter(off_screen=True, window_size=list(size))
    p.set_background("black")
    if mode != "surfaces-only":
        v8, vvox, box = green_volume(vol, voxel_um, vol_px)
        cmap = LinearSegmentedColormap.from_list("gc", [(0, 0.10, 0), (0.05, 0.75, 0.05), (0.6, 1, 0.6)])
        x = np.linspace(0, 1, 256)
        # nothing outside tissue, faint tissue context, opaque GC-bright voxels; dimmer around surfaces
        peak = 0.6 if mode == "volume" else 0.3
        opacity = np.where(x > 0, 0.003 + peak * np.clip((x - 0.35) / 0.65, 0, 1) ** 1.8, 0.0)
        actor = p.add_volume(_image(v8, vvox, "gc"), scalars="gc", cmap=cmap, opacity="linear", clim=(0, 255),
                             shade=False, show_scalar_bar=False, opacity_unit_distance=4.0 * max(vvox),
                             mapper="smart")
        otf = actor.prop.GetScalarOpacity()            # set directly: pyvista maps an array onto the wrong domain
        otf.RemoveAllPoints()
        for i, o in enumerate(opacity):
            otf.AddPoint(float(i), float(o))
        if log:
            log("volume %s at %s um" % (v8.shape, tuple(round(v, 1) for v in vvox)))
    if mode != "volume":                                    # frame every object, also where the tissue is dim
        lb = _bbox(labels > 0, voxel_um)
        box = lb if mode == "surfaces-only" else (np.minimum(box[0], lb[0]), np.maximum(box[1], lb[1]))
    if mode != "volume":
        mesh = surfaces(labels, voxel_um, lab_px, label_colors(int(labels.max())))
        if log:
            log("surfaces: %d objects, %d triangles" % (int(labels.max()), mesh.n_cells))
        if mesh.n_cells:
            p.add_mesh(mesh, scalars="rgb", rgb=True, smooth_shading=True, specular=0.3, ambient=0.15,
                       opacity=1.0 if mode == "surfaces-only" else 0.85)
    ext = box[1] - box[0]                                                           # x, y, z of the tissue
    if title:
        title += "\nbox X %.1f x Y %.1f x Z %.1f mm" % tuple(ext / 1000.0)
        p.add_text(title, position="upper_left", font_size=9, color="white")
    p.add_axes(color="white", line_width=3, x_color="#ff0000", y_color="#00ff00", z_color="#2850ff",   # in _FIXED
               viewport=(0, 0, 0.32, 0.32 * size[0] / float(size[1])))                       # square, lower left
    p.enable_parallel_projection()
    frames = []
    p.show(auto_close=False)
    for pos, foc, up, scale in _orbit(ext, (box[0] + box[1]) / 2.0, n_frames, size[0] / float(size[1])):
        p.camera.position, p.camera.focal_point, p.camera.up = pos, foc, up
        p.camera.parallel_scale = scale
        p.reset_camera_clipping_range()
        p.render()
        frames.append(_gif_frame(Image.fromarray(p.screenshot(return_img=True))))
    p.close()
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=int(round(1000.0 / fps)), loop=0,
                   disposal=2)
    if log:
        log("wrote %s (%d frames, %.1f MB)" % (path, n_frames, os.path.getsize(path) / 1e6))
    return path


def render(run_dir, raw_path, modes=("volume", "surfaces"), out_dir=None, title="", log=None, **kw):
    """<mode>.gif per mode for a run folder; returns their paths."""
    from .. import runs
    from .grid import raw_on_grid
    labels, meta = runs.load_run(run_dir)
    vol = raw_on_grid(raw_path, labels, meta, log=log)
    out_dir = out_dir or run_dir
    os.makedirs(out_dir, exist_ok=True)
    head = "%s%s  %d objects" % (title + "  " if title else "", meta["method"], meta["n_objects"])
    out = []
    names = {"volume": "GC channel, volume", "surfaces": "objects + GC volume", "surfaces-only": "objects"}
    for m in modes:
        out.append(render_gif(vol, labels, meta["voxel_um_zyx"], os.path.join(out_dir, m + ".gif"), m,
                              title="%s | %s" % (head, names[m]), log=log, **kw))
    return out
