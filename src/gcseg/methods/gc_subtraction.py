"""GC = signal in the GC channel that the reference channel does not explain.

    excess = (gc - b_gc) - k_local * (ref - b_ref)       k_local = local gain ch2/ch1 fitted on reference-bright tissue
    feature = excess / local GC-channel tissue level     (unitless "excess fraction", ~0 outside GCs)
    feature -= masked local mean of the feature           (removes broad diffuse ch2 haze, e.g. the central
                                                           cavity of a spleen; compact GC peaks are excluded
                                                           from that mean, so they survive). Limit: haze with an
                                                           abrupt edge can leave thin rim objects along that edge.

then 3D hysteresis on the feature inside the tissue (minus an edge margin). Both channels carry the same
autofluorescence / scattering / shading; the GC stain only adds to ch2, so the channel-normalised subtraction
cancels everything except the GCs. Supersedes the earlier flattened-difference method (gc_hysteresis).
"""
import numpy as np

from .. import ops
from ..params import Param, Role
from ..registry import Method, register


@register
class GCSubtraction(Method):
    name = "gc_subtraction"
    title = "GC subtraction"
    summary = "GC channel minus locally gain-matched reference channel, normalised, 3D hysteresis inside tissue."
    roles = (
        Role("gc", "Channel where germinal centres are bright (green, normally 2).", 2, "GC channel"),
        Role("ref", "Channel subtracted as mask; GCs absent here (red, normally 1).", 1, "Reference channel"),
    )
    params = (
        Param("seed", 5.0, "Hysteresis high threshold on the GC contrast: local z-score (default) or, with Local contrast sigma = 0, the excess fraction (use ~0.5 there). Raise to be stricter.", 0.0, 10.0, False, "Seed threshold", "fraction"),
        Param("grow", 2.0, "Hysteresis low threshold (same units as seed; ~0.3 in excess-fraction mode). Lower grows objects further; too low leaks into haze.", 0.0, 10.0, False, "Grow threshold", "fraction"),
        Param("min_vol_um3", 3.0e4, "Objects smaller than this are dropped. 3e4 um3 is ~39 um across; a median GC is ~2e6 um3 (162 um).", 0.0, 1.0e8, False, "Min volume", "um3"),
        Param("max_vol_um3", 0.0, "0 = NO LIMIT (default). Otherwise objects larger than this are dropped, e.g. merged haze. For scale: the largest GC in one mouse spleen was ~2.2e7 um3 (349 um across); 2.5e7 only catches oversized merges.", 0.0, 1.0e11, False, "Max volume", "um3"),
        Param("edge_margin_um", 30.0, "Ignore this rim just inside the tissue surface.", 0.0, 500.0, True, "Edge margin", "um"),
        Param("gain_sigma_um", 60.0, "Gaussian sigma over which the GC/reference gain is fitted (handles channel-specific shading).", 5.0, 1000.0, True, "Gain sigma", "um"),
        Param("level_sigma_um", 150.0, "Gaussian sigma of the local GC-channel level used to normalise the excess.", 10.0, 2000.0, True, "Level sigma", "um"),
        Param("smooth_um", 7.0, "Gaussian sigma pre-smoothing both channels (noise).", 0.0, 100.0, True, "Smoothing sigma", "um"),
        Param("bg_sigma_um", 100.0, "Gaussian sigma of the masked local background removed from the excess (kills broad haze; keep larger than a GC radius).", 0.0, 2000.0, True, "Background sigma", "um"),
        Param("peak_cap", 0.3, "Excess above this is treated as GC and excluded when estimating the local background.", 0.0, 10.0, True, "Background peak cap", "fraction"),
        Param("contrast_sigma_um", 150.0, "If > 0 (default 150): divide the background-corrected excess by its local spread (robust z-score over this Gaussian sigma), so GCs are judged against their own neighbourhood; seed/grow are then in z units. 0 = off (excess fraction; seed ~0.5, grow ~0.3).", 0.0, 2000.0, True, "Local contrast sigma", "um"),
        Param("ref_quantile", 0.5, "Gain is fitted on tissue where the reference is above this quantile (reference-bright, GC-free tissue).", 0.0, 0.99, True, "Gain fit quantile", "quantile"),
        Param("grow_core", 3.0, "Stricter grow threshold for object cores (between Grow and Seed; ~0.4 in excess-fraction mode). Cores are re-grown into the Grow mask by at most Regrow distance, which cuts long low-contrast tails and sheets. 0 = off.", 0.0, 10.0, True, "Core grow threshold", "fraction"),
        Param("regrow_um", 30.0, "How far a core may grow back into the Grow mask (restores sharp GC edges, not long tails).", 0.0, 500.0, True, "Regrow distance", "um"),
        Param("compact_max", 6.0, "Objects with volume / inscribed ball above this (sheets, ribbons, merges; a GC is ~2-5) are opened and split. 0 = off.", 0.0, 100.0, True, "Compactness limit", "ratio"),
        Param("open_um", 25.0, "Opening radius for non-compact objects: parts thinner than twice this are removed.", 0.0, 200.0, True, "Opening radius", "um"),
        Param("elong_max", 4.0, "Objects or pieces whose major/minor axis ratio is at or above this are treated as streaks.", 1.0, 100.0, True, "Elongation limit", "ratio"),
    )

    def feature(self, ref, gc, voxel_um, tissue, smooth_um, gain_sigma_um, level_sigma_um, ref_quantile,
                workers=None, step=None, bg_sigma_um=100.0, peak_cap=0.3, contrast_sigma_um=150.0):
        """Smooth fields live on coarse grids and are upsampled per z-chunk inside fused, threaded passes, so only a
        few full-size arrays exist at a time (same per-voxel arithmetic as the whole-volume expressions)."""
        step = step or (lambda frac, msg="": None)
        n = tissue.shape[0]
        up = ops.upsample_labels
        b_ref, b_gc = ops.background_level(ref, tissue), ops.background_level(gc, tissue)
        sig = ops.sigma_px(smooth_um, voxel_um)
        s_ref = ref - b_ref
        if smooth_um > 0:
            s_ref = ops.gaussian_filter_p(s_ref, sig, workers)
        s_gc = gc - b_gc
        if smooth_um > 0:
            s_gc = ops.gaussian_filter_p(s_gc, sig, workers)
        step(0.3, "smoothed (bg ref %.0f, gc %.0f)" % (b_ref, b_gc))
        vals = s_ref[tissue]
        thr = float(np.quantile(vals[:: max(1, vals.size // 2000000)], ref_quantile)) if vals.size else 0.0
        del vals
        fitw = tissue & (s_ref > thr)
        k_global = float(np.median(s_gc[fitw] / np.maximum(s_ref[fitw], 1.0))) if fitw.any() else 1.0
        num, sup, fk = ops.local_mean_coarse(lambda a, b: (s_gc[a:b], fitw[a:b]), s_gc.shape, voxel_um, gain_sigma_um,
                                             workers)
        den, _, _ = ops.local_mean_coarse(lambda a, b: (s_ref[a:b], fitw[a:b]), s_ref.shape, voxel_um, gain_sigma_um,
                                          workers)
        del fitw
        step(0.55, "gain fitted (global k=%.2f)" % k_global)
        lev, _, fl = ops.local_mean_coarse(lambda a, b: (s_gc[a:b], tissue[a:b]), s_gc.shape, voxel_um, level_sigma_um,
                                           workers)
        lev_t = ops.gather_p(lambda a, b: up(lev, fl, tissue.shape, a, b)[tissue[a:b]], n, workers)
        floor = max(1.0, float(np.median(lev_t)) * 0.05) if lev_t.size else 1.0
        del lev_t
        feat = np.empty(tissue.shape, np.float32)

        def excess(a, b):
            sp, dn = up(sup, fk, tissue.shape, a, b), up(den, fk, tissue.shape, a, b)
            k = np.where((sp > 0.05) & (dn > 1.0), up(num, fk, tissue.shape, a, b) / np.maximum(dn, 1.0),
                         k_global).astype(np.float32)
            feat[a:b] = ((s_gc[a:b] - k * s_ref[a:b]) / np.maximum(up(lev, fl, tissue.shape, a, b), floor)
                         ).astype(np.float32)

        ops.pmap_chunks(excess, n, workers)
        del s_gc, s_ref
        step(0.65, "excess fraction")
        if bg_sigma_um > 0:
            feat = self.remove_background(feat, tissue, voxel_um, bg_sigma_um, peak_cap, workers, out=feat)
            step(0.75, "masked local background removed")
        if contrast_sigma_um > 0:
            feat = self.local_zscore(feat, tissue, voxel_um, contrast_sigma_um, peak_cap, workers, out=feat)
            step(0.8, "local contrast (z-score)")
        return feat

    @staticmethod
    def local_zscore(feat, tissue, voxel_um, sigma_um, cap, workers=None, out=None):
        """feat / local RMS of feat over non-peak tissue (feat is ~0-mean after background removal). Peaks above `cap`
        are excluded from the spread estimate so GCs do not inflate their own noise level. `out=feat` works in place."""
        n = feat.shape[0]

        def chunk(a, b):
            f, w = feat[a:b], tissue[a:b] & (feat[a:b] <= cap)
            return np.where(w, f * f, 0.0), w

        var, _sup, f = ops.local_mean_coarse(chunk, feat.shape, voxel_um, sigma_um, workers)

        def sd(a, b):
            return np.sqrt(np.maximum(ops.upsample_labels(var, f, feat.shape, a, b), 0.0))

        sd_t = ops.gather_p(lambda a, b: sd(a, b)[tissue[a:b]], n, workers)
        floor = max(1e-3, float(np.median(sd_t)) * 0.2) if sd_t.size else 1e-3
        del sd_t
        out = np.empty(feat.shape, np.float32) if out is None else out

        def apply(a, b):
            out[a:b] = (feat[a:b] / np.maximum(sd(a, b), floor)).astype(np.float32)

        ops.pmap_chunks(apply, n, workers)
        return out

    @staticmethod
    def remove_background(feat, tissue, voxel_um, sigma_um, cap, workers=None, passes=2, out=None):
        """feat - local mean of feat over tissue voxels that are not peaks (feat - bg <= cap). Two passes:
        the first background still includes GC tails, the second excludes everything found above `cap`.
        `out=feat` works in place."""
        if passes <= 0:
            return feat
        n = feat.shape[0]
        excluded = np.zeros(feat.shape, bool) if passes > 1 else None
        out = np.empty(feat.shape, feat.dtype) if out is None else out
        for p in range(passes):
            def chunk(a, b, first=(p == 0)):
                w = tissue[a:b] if first else tissue[a:b] & ~excluded[a:b]
                return np.where(w, feat[a:b], 0.0), w

            bg, _sup, f = ops.local_mean_coarse(chunk, feat.shape, voxel_um, sigma_um, workers)

            def apply(a, b, last=(p == passes - 1)):
                d = feat[a:b] - ops.upsample_labels(bg, f, feat.shape, a, b)
                if last:
                    out[a:b] = d
                else:
                    excluded[a:b] = d > cap

            ops.pmap_chunks(apply, n, workers)
        return out

    @staticmethod
    def check_thresholds(seed, grow, contrast_sigma_um, grow_core=0.0):
        """Seed/grow are in z units in local-contrast mode but excess fractions otherwise. A pipeline saved with the
        old mode keeps 0.5 / 0.3 when the script gains the contrast parameter -> nearly all tissue gets segmented.
        Refuse that combination instead of producing a wrong result. The core threshold must lie between them."""
        if contrast_sigma_um > 0 and (seed < 1.5 or grow < 0.75):
            raise ValueError(
                "Seed %.3g / Grow %.3g look like excess-fraction thresholds, but Local contrast sigma = %g um selects "
                "the z-score feature (typical Seed 5, Grow 2). Set Seed/Grow to z-score values, or set Local contrast "
                "sigma to 0 to keep the excess-fraction mode." % (seed, grow, contrast_sigma_um))
        if contrast_sigma_um <= 0 and seed > 3:
            raise ValueError(
                "Seed %.3g looks like a z-score threshold, but Local contrast sigma = 0 selects the excess-fraction "
                "feature (typical Seed 0.5, Grow 0.3)." % seed)
        if grow_core > 0 and not (grow <= grow_core <= seed):
            raise ValueError(
                "Core grow threshold %.3g must lie between Grow %.3g and Seed %.3g (typical 3 with Seed 5 / Grow 2, "
                "~0.4 with 0.5 / 0.3), or be 0 to turn core regrowth off." % (grow_core, grow, seed))

    def run(self, volumes, voxel_um, progress=None, workers=None, seed=5.0, grow=2.0, min_vol_um3=3.0e4, max_vol_um3=0.0,
            edge_margin_um=30.0, gain_sigma_um=60.0, level_sigma_um=150.0, smooth_um=7.0, bg_sigma_um=100.0,
            peak_cap=0.3, contrast_sigma_um=150.0, ref_quantile=0.5, grow_core=3.0, regrow_um=30.0, compact_max=6.0,
            open_um=25.0, elong_max=4.0):
        self.check_thresholds(seed, grow, contrast_sigma_um, grow_core)
        step = progress or (lambda frac, msg="": None)
        ref = np.asarray(volumes["ref"], np.float32)
        gc = np.asarray(volumes["gc"], np.float32)
        tissue = ops.tissue_mask(ref, gc, voxel_um, workers=workers)
        step(0.15, "tissue mask (%.1f%% of volume)" % (100.0 * tissue.mean()))
        feat = self.feature(ref, gc, voxel_um, tissue, smooth_um, gain_sigma_um, level_sigma_um, ref_quantile,
                            workers, step, bg_sigma_um, peak_cap, contrast_sigma_um)
        feat[~ops.erode_from_surface_p(tissue, voxel_um, edge_margin_um, workers)] = -np.inf
        min_vox = int(np.ceil(min_vol_um3 / float(np.prod(voxel_um))))
        # == label_min_size(fill_holes(hysteresis)): fill holes BEFORE the size filter, then label
        lab, n = ops.hysteresis_objects(feat, grow, seed, min_vox, workers)
        step(0.85, "hysteresis (%d)" % n)
        if grow_core > 0:
            core_lab = ops.core_labels(feat, lab, grow_core, seed, min_vox, workers)   # per loose object
            del feat
            lab, n = ops.regrow_cores(core_lab, lab, voxel_um, regrow_um, workers)
            step(0.9, "cores re-grown (%d)" % n)
        else:
            del feat
        if compact_max > 0:
            lab, n = ops.reshape_noncompact(lab, voxel_um, compact_max, open_um, elong_max, min_vol_um3,
                                            workers=workers)
            step(0.95, "non-compact objects reshaped (%d)" % n)
        # max volume last, so it applies to the final objects (also 1-based relabel after the steps above)
        max_vox = max(1, int(max_vol_um3 / float(np.prod(voxel_um)))) if max_vol_um3 > 0 else 0   # >0 always limits
        if max_vox and n:
            sizes = np.bincount(lab.ravel(), minlength=n + 1)
            keep = sizes <= max_vox
            keep[0] = False
            new = np.zeros(n + 1, np.int64)
            new[keep] = np.arange(1, int(keep.sum()) + 1)
            lab, n = new[lab], int(keep.sum())
        step(1.0, "%d objects" % n)
        return lab.astype(np.uint16 if n < 65535 else np.uint32)
