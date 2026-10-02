"""GC = signal in the GC channel that the reference channel does not explain.

    excess = (gc - b_gc) - k_local * (ref - b_ref)       k_local = local gain ch2/ch1 fitted on reference-bright tissue
    feature = excess / local GC-channel tissue level     (unitless "excess fraction", ~0 outside GCs)
    feature -= masked local mean of the feature           (removes broad diffuse ch2 haze, e.g. the central
                                                           cavity of the T1014F sample; compact GC peaks are excluded
                                                           from that mean, so they survive). Limit: haze with an
                                                           abrupt edge can leave thin rim objects along that edge.

then 3D hysteresis on the feature inside the tissue (minus an edge margin). Both channels carry the same
autofluorescence / scattering / shading; the GC stain only adds to ch2, so the channel-normalised subtraction
cancels everything except the GCs. Supersedes the earlier flattened-difference method (gc_hysteresis).
"""
import numpy as np
from skimage.filters import apply_hysteresis_threshold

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
        Param("max_vol_um3", 0.0, "0 = NO LIMIT (default). Otherwise objects larger than this are dropped, e.g. merged haze. For scale: the largest GC in T1014F was ~2.2e7 um3 (349 um across); 2.5e7 only catches oversized merges.", 0.0, 1.0e11, False, "Max volume", "um3"),
        Param("edge_margin_um", 30.0, "Ignore this rim just inside the tissue surface.", 0.0, 500.0, True, "Edge margin", "um"),
        Param("gain_sigma_um", 60.0, "Gaussian sigma over which the GC/reference gain is fitted (handles channel-specific shading).", 5.0, 1000.0, True, "Gain sigma", "um"),
        Param("level_sigma_um", 150.0, "Gaussian sigma of the local GC-channel level used to normalise the excess.", 10.0, 2000.0, True, "Level sigma", "um"),
        Param("smooth_um", 7.0, "Gaussian sigma pre-smoothing both channels (noise).", 0.0, 100.0, True, "Smoothing sigma", "um"),
        Param("bg_sigma_um", 100.0, "Gaussian sigma of the masked local background removed from the excess (kills broad haze; keep larger than a GC radius).", 0.0, 2000.0, True, "Background sigma", "um"),
        Param("peak_cap", 0.3, "Excess above this is treated as GC and excluded when estimating the local background.", 0.0, 10.0, True, "Background peak cap", "fraction"),
        Param("contrast_sigma_um", 150.0, "If > 0 (default 150): divide the background-corrected excess by its local spread (robust z-score over this Gaussian sigma), so GCs are judged against their own neighbourhood; seed/grow are then in z units. 0 = off (excess fraction; seed ~0.5, grow ~0.3).", 0.0, 2000.0, True, "Local contrast sigma", "um"),
        Param("ref_quantile", 0.5, "Gain is fitted on tissue where the reference is above this quantile (reference-bright, GC-free tissue).", 0.0, 0.99, True, "Gain fit quantile", "quantile"),
    )

    def feature(self, ref, gc, voxel_um, tissue, smooth_um, gain_sigma_um, level_sigma_um, ref_quantile,
                workers=None, step=None, bg_sigma_um=100.0, peak_cap=0.3, contrast_sigma_um=150.0):
        step = step or (lambda frac, msg="": None)
        b_ref, b_gc = ops.background_level(ref, tissue), ops.background_level(gc, tissue)
        sig = ops.sigma_px(smooth_um, voxel_um)
        s_ref = ref - b_ref
        s_gc = gc - b_gc
        if smooth_um > 0:
            s_ref = ops.gaussian_filter_p(s_ref, sig, workers)
            s_gc = ops.gaussian_filter_p(s_gc, sig, workers)
        step(0.3, "smoothed (bg ref %.0f, gc %.0f)" % (b_ref, b_gc))
        vals = s_ref[tissue]
        thr = float(np.quantile(vals[:: max(1, vals.size // 2000000)], ref_quantile)) if vals.size else 0.0
        fitw = tissue & (s_ref > thr)
        k_global = float(np.median(s_gc[fitw] / np.maximum(s_ref[fitw], 1.0))) if fitw.any() else 1.0
        num, sup = ops.local_mean(s_gc, fitw, voxel_um, gain_sigma_um, workers)
        den, _ = ops.local_mean(s_ref, fitw, voxel_um, gain_sigma_um, workers)
        k = np.where((sup > 0.05) & (den > 1.0), num / np.maximum(den, 1.0), k_global).astype(np.float32)
        step(0.55, "gain fitted (global k=%.2f)" % k_global)
        lev, _ = ops.local_mean(s_gc, tissue, voxel_um, level_sigma_um, workers)
        floor = max(1.0, float(np.median(lev[tissue])) * 0.05) if tissue.any() else 1.0
        feat = ((s_gc - k * s_ref) / np.maximum(lev, floor)).astype(np.float32)
        step(0.65, "excess fraction")
        if bg_sigma_um > 0:
            feat = self.remove_background(feat, tissue, voxel_um, bg_sigma_um, peak_cap, workers)
            step(0.75, "masked local background removed")
        if contrast_sigma_um > 0:
            feat = self.local_zscore(feat, tissue, voxel_um, contrast_sigma_um, peak_cap, workers)
            step(0.8, "local contrast (z-score)")
        return feat

    @staticmethod
    def local_zscore(feat, tissue, voxel_um, sigma_um, cap, workers=None):
        """feat / local RMS of feat over non-peak tissue (feat is ~0-mean after background removal). Peaks above `cap`
        are excluded from the spread estimate so GCs do not inflate their own noise level."""
        w = tissue & (feat <= cap)
        var, _sup = ops.local_mean(np.where(w, feat * feat, 0.0), w, voxel_um, sigma_um, workers)
        sd = np.sqrt(np.maximum(var, 0.0))
        floor = max(1e-3, float(np.median(sd[tissue])) * 0.2) if tissue.any() else 1e-3
        return (feat / np.maximum(sd, floor)).astype(np.float32)

    @staticmethod
    def remove_background(feat, tissue, voxel_um, sigma_um, cap, workers=None, passes=2):
        """feat - local mean of feat over tissue voxels that are not peaks (feat - bg <= cap). Two passes:
        the first background still includes GC tails, the second excludes everything found above `cap`."""
        excluded = np.zeros(feat.shape, bool)
        out = feat
        for _ in range(passes):
            w = tissue & ~excluded
            bg, _sup = ops.local_mean(np.where(w, feat, 0.0), w, voxel_um, sigma_um, workers)
            out = feat - bg
            excluded = out > cap
        return out

    @staticmethod
    def check_thresholds(seed, grow, contrast_sigma_um):
        """Seed/grow are in z units in local-contrast mode but excess fractions otherwise. A pipeline saved with the
        old mode keeps 0.5 / 0.3 when the script gains the contrast parameter -> nearly all tissue gets segmented.
        Refuse that combination instead of producing a wrong result."""
        if contrast_sigma_um > 0 and (seed < 1.5 or grow < 0.75):
            raise ValueError(
                "Seed %.3g / Grow %.3g look like excess-fraction thresholds, but Local contrast sigma = %g um selects "
                "the z-score feature (typical Seed 5, Grow 2). Set Seed/Grow to z-score values, or set Local contrast "
                "sigma to 0 to keep the excess-fraction mode." % (seed, grow, contrast_sigma_um))
        if contrast_sigma_um <= 0 and seed > 3:
            raise ValueError(
                "Seed %.3g looks like a z-score threshold, but Local contrast sigma = 0 selects the excess-fraction "
                "feature (typical Seed 0.5, Grow 0.3)." % seed)

    def run(self, volumes, voxel_um, progress=None, workers=None, seed=5.0, grow=2.0, min_vol_um3=3.0e4, max_vol_um3=0.0,
            edge_margin_um=30.0, gain_sigma_um=60.0, level_sigma_um=150.0, smooth_um=7.0, bg_sigma_um=100.0,
            peak_cap=0.3, contrast_sigma_um=150.0, ref_quantile=0.5):
        self.check_thresholds(seed, grow, contrast_sigma_um)
        step = progress or (lambda frac, msg="": None)
        ref = np.asarray(volumes["ref"], np.float32)
        gc = np.asarray(volumes["gc"], np.float32)
        tissue = ops.tissue_mask(ref, gc, voxel_um, workers=workers)
        step(0.15, "tissue mask (%.1f%% of volume)" % (100.0 * tissue.mean()))
        feat = self.feature(ref, gc, voxel_um, tissue, smooth_um, gain_sigma_um, level_sigma_um, ref_quantile,
                            workers, step, bg_sigma_um, peak_cap, contrast_sigma_um)
        feat[~ops.erode_from_surface_p(tissue, voxel_um, edge_margin_um, workers)] = -np.inf
        mask = apply_hysteresis_threshold(feat, grow, seed)
        del feat
        step(0.85, "hysteresis")
        min_vox = int(np.ceil(min_vol_um3 / float(np.prod(voxel_um))))
        # fill holes BEFORE the size filter (same order as scipy-based versions: fill, then filter/label)
        max_vox = max(1, int(max_vol_um3 / float(np.prod(voxel_um)))) if max_vol_um3 > 0 else 0   # >0 always limits
        lab, n = ops.label_min_size(ops.fill_holes(mask), min_vox, max_vox)
        step(1.0, "%d objects" % n)
        return lab.astype(np.uint16 if n < 65535 else np.uint32)
