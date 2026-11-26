# Method `gc_subtraction`

Code: [`src/gcseg/methods/gc_subtraction.py`](../../src/gcseg/methods/gc_subtraction.py) (shape helpers in
[`src/gcseg/ops.py`](../../src/gcseg/ops.py): `regrow_cores`, `reshape_noncompact`). Same code in every front end
(headless, arivis, GC Studio, CLI).

## Idea

GCs are bright in the GC channel (ch2, green) and absent from the reference channel (ch1, red). Both channels share
the same autofluorescence, scattering and depth shading, so the reference is used as a subtraction mask. What is
left is a feature that is about 0 in tissue and follicles and high in GCs. Hysteresis on that feature gives the
objects, and a shape check keeps them blob-like.

## Workflow

```mermaid
flowchart LR
    IN["GC + reference<br/>channels"] --> T["1 Tissue mask"]
    T --> K["2 Local gain<br/>gc / ref"]
    K --> E["3 Excess<br/>fraction"]
    E --> B["4 Background<br/>removal"]
    B --> Z["5 Local<br/>z-score"]
    Z --> H["6 Hysteresis<br/>seed 5 / grow 2"]
    Z --> C["7a Core hysteresis<br/>seed 5 / grow 3"]
    H --> R["7b Regrow cores<br/>into grow-2 mask, 30 um"]
    C --> R
    R --> S{"8 Compact<br/>blob?"}
    S -- yes --> KEEP["keep"]
    S -- no --> O["open 25 um,<br/>split at necks,<br/>drop streaks"]
    KEEP --> MX["9 Max volume"]
    O --> MX
    MX --> OUT["GC labels:<br/>count, volume,<br/>GC / spleen"]
    T -. spleen volume .-> OUT
```

## Steps

Notation: $g$ and $r$ are the GC and reference channels, $T$ the tissue mask, $G_\sigma *$ a 3D Gaussian of sigma
$\sigma$ (µm), and the masked local mean of $f$ over the voxels $w$ is

```math
\langle f \rangle_{\sigma,w} = \frac{G_\sigma * (f\,w)}{G_\sigma * w}
```

Each step below shows its XY maximum-intensity projection (MIP over Z) on M434F, made with the same functions
as the method (`step0` = input: GC channel green, reference magenta).

<img src="img/gc_subtraction/step0_input.png" width="320" alt="Step 0: input channels, XY MIP of M434F">

1. **Tissue mask**: Otsu threshold on the log of both channels, largest component, holes filled:
   $T = \mathrm{fill}\big(\mathrm{largest}\{\log(1 + G_{10} * (g + r)) > t_{\mathrm{Otsu}}\}\big)$.
   Its volume $V_T$ is the spleen volume used for "GC volume relative to spleen".

   <img src="img/gc_subtraction/step1_tissue.png" width="320" alt="Step 1: Tissue mask, XY MIP of M434F">

2. **Channel normalisation**: subtract each channel's background $b$ (median outside $T$) and smooth
   (`Smoothing sigma` $\sigma_s$ = 7 µm): $s_g = G_{\sigma_s} * (g - b_g)$, $s_r = G_{\sigma_s} * (r - b_r)$.
   Then fit a *local* gain over reference-bright tissue $w_k = T \wedge (s_r > Q_{0.5}(s_r))$
   (`Gain fit quantile` 0.5, `Gain sigma` $\sigma_k$ = 60 µm):

   ```math
   k = \frac{\langle s_g \rangle_{\sigma_k, w_k}}{\langle s_r \rangle_{\sigma_k, w_k}}
   ```

   <img src="img/gc_subtraction/step2_gain.png" width="320" alt="Step 2: Local gain k, XY MIP of M434F">

3. **Excess fraction** (`Level sigma` $\sigma_L$ = 150 µm), about 0 in tissue and follicles, high in GCs:

   ```math
   e = \frac{s_g - k\,s_r}{\max\!\big(\langle s_g \rangle_{\sigma_L, T},\; L_0\big)}
   ```

   with the floor $L_0$ = 5% of the median level over $T$.

   <img src="img/gc_subtraction/step3_excess.png" width="320" alt="Step 3: Excess fraction e, XY MIP of M434F">

4. **Masked local background removal** (`Background sigma` $\sigma_b$ = 100 µm, `Background peak cap` $c$ = 0.3),
   two passes; the second excludes every voxel the first one found above the cap:

   ```math
   e' = e - \langle e \rangle_{\sigma_b,\, w_b}, \qquad w_b = T \wedge (e' \le c)\ \text{(from the previous pass)}
   ```

   A broad diffuse ch2 glow (e.g. the central cavity of T1014F) cancels; a compact GC is excluded from the average
   and keeps its height. $\sigma_b = 0$ turns it off.

   <img src="img/gc_subtraction/step4_background.png" width="320" alt="Step 4: Background removed e', XY MIP of M434F">

5. **Local contrast** (`Local contrast sigma` $\sigma_c$ = 150 µm), a local z-score against the spread of the
   non-peak tissue $w_c = T \wedge (e' \le c)$:

   ```math
   z = \frac{e'}{\max\!\big(\sqrt{\langle e'^2 \rangle_{\sigma_c, w_c}},\; \epsilon\big)}
   ```

   with $\epsilon$ = 20% of the median spread. $\sigma_c = 0$ = off (thresholds are then on $e'$, ~0.5 / 0.3).

   <img src="img/gc_subtraction/step5_zscore.png" width="320" alt="Step 5: Local z-score z, XY MIP of M434F">

6. **3D hysteresis** inside the tissue minus a rim (`Edge margin` $m$ = 30 µm):
   $M = \mathrm{fill}\big(\mathrm{hyst}(z;\ \text{grow } 2,\ \text{seed } 5)\big) \cap T_{\ominus m}$,
   labelled, objects below `Min volume` (30000 µm³) dropped.

   <img src="img/gc_subtraction/step6_hysteresis.png" width="320" alt="Step 6: Hysteresis objects, XY MIP of M434F">

7. **Core regrowth** (`Core grow threshold` 3, `Regrow distance` $D$ = 30 µm): a stricter hysteresis
   $C = \mathrm{hyst}(z;\ 3,\ 5)$ gives each GC's core $C_i$. Each core is re-grown into $M$ by at most $D$:

   ```math
   O_i = \text{part of } \{x \in M : d(x, C_i) \le D,\ C_i \text{ nearest}\} \text{ connected to } C_i
   ```

   A GC's sharp edge is restored, while long low-contrast tails, sheets and bridges that grow 2 attaches to it are
   cut. 0 = off.

   <img src="img/gc_subtraction/step7_regrow.png" width="320" alt="Step 7: Regrown cores, XY MIP of M434F">

8. **Shape check** (`Compactness limit` $\rho_{\max}$ = 6, `Opening radius` $r_o$ = 25 µm, `Elongation limit`
   $\varepsilon_{\max}$ = 4). For each object of volume $V$, largest inscribed radius $r_{\mathrm{in}}$ (max of the
   distance transform) and coordinate-covariance eigenvalues $\lambda_1 \ge \lambda_2 \ge \lambda_3$:

   ```math
   \rho = \frac{V}{\tfrac{4}{3}\pi r_{\mathrm{in}}^3}, \qquad \varepsilon = \sqrt{\lambda_1 / \lambda_3}
   ```

   A GC is a blob ($\rho \approx 2$–$5$). If $\rho < \rho_{\max}$ and $\varepsilon < \varepsilon_{\max}$ the object is
   kept unchanged. Otherwise it is opened with a ball of radius $r_o$ (removes parts thinner than $2 r_o$ = 50 µm),
   split at necks (watershed on $-d$, seeds = h-maxima of the distance map $d$ with $h$ = 10 µm), and pieces with
   $V <$ `Min volume` or $\varepsilon \ge \varepsilon_{\max}$ are dropped. $\rho_{\max} = 0$ = off.

   <img src="img/gc_subtraction/step8_shape.png" width="320" alt="Step 8: Final GCs after shape check, XY MIP of M434F">

9. **Maximum volume** (optional, 0 = no limit) on the final objects.

Readouts per sample: number of GCs $N$, per-GC volumes $V_i$, total $\sum_i V_i$, and the fraction
$\sum_i V_i / V_T$ of the spleen.

A mismatch between mode and thresholds is refused (z-score values with local contrast off, or the reverse, or a core
threshold outside grow..seed), so a stale pipeline fails loudly instead of segmenting all tissue.

All thresholds are unitless or in µm and the voxel size is taken from the data, so results do not depend on the
analysis grid. Heavy steps are multi-threaded and match the serial code exactly.

## Parameters

| Name (GUI) | Key | Default | Level |
|---|---|---|---|
| Seed threshold | `seed` | 5 (z) | basic |
| Grow threshold | `grow` | 2 (z) | basic |
| Min volume | `min_vol_um3` | 30000 µm³ | basic |
| Max volume | `max_vol_um3` | 0 = no limit | basic |
| Edge margin | `edge_margin_um` | 30 µm | advanced |
| Gain sigma | `gain_sigma_um` | 60 µm | advanced |
| Level sigma | `level_sigma_um` | 150 µm | advanced |
| Smoothing sigma | `smooth_um` | 7 µm | advanced |
| Background sigma | `bg_sigma_um` | 100 µm | advanced |
| Background peak cap | `peak_cap` | 0.3 | advanced |
| Local contrast sigma | `contrast_sigma_um` | 150 µm | advanced |
| Gain fit quantile | `ref_quantile` | 0.5 | advanced |
| Core grow threshold | `grow_core` | 3 (z), 0 = off | advanced |
| Regrow distance | `regrow_um` | 30 µm | advanced |
| Compactness limit | `compact_max` | 6, 0 = off | advanced |
| Opening radius | `open_um` | 25 µm | advanced |
| Elongation limit | `elong_max` | 4 | advanced |

`pixi run gcseg list` prints the full descriptions and ranges. Per-sample values live in `<sample>.gcseg.yaml`.

## Why steps 7–8

With only steps 1–6, the grow-2 mask attached mm-long ribbons and sheets to real GCs. These came from rims along the
tissue surface, from tissue zones where the gc/ref ratio changes (a plateau of z ≈ 2–3 with a sharp edge), and from
light-sheet streaks. Real GCs are compact, reach z > 8 and have sharp edges into the dark follicle.

| Sample | Version | GCs | Total GC volume | GC / spleen | Median GC volume |
|---|---|---|---|---|---|
| M434F | steps 1–6 | 476 | 0.57 mm³ | 0.65% | 0.0006 mm³ |
| M434F | steps 1–9 | 416 | 0.34 mm³ | 0.38% | 0.0006 mm³ |
| T1014F | steps 1–6 | 588 | 2.54 mm³ | 3.84% | 0.0025 mm³ |
| T1014F | steps 1–9 | 606 | 2.34 mm³ | 3.54% | 0.0025 mm³ |

On M434F, 24 non-blob objects held 36% of the total GC volume before the fix. The median GC size is unchanged, so
the removed volume was the ribbons, not real GCs.

## Known limits

- A few very small GCs (< ~50 µm across) that are part of a non-compact object can be lost in step 8.
- A few bead-sized objects can remain along a bright tissue rim.
- Faint GCs in dark follicles may need a lower seed: some real GCs only reach z ≈ 3–4 and are never seeded at 5.
  With steps 7–8 guarding against plateau artefacts, M434F and T1014F use `seed: 4` in their `.gcseg.yaml`
  (M434F 416 → 591 GCs, 0.38 → 0.45% of spleen; T1014F 605 → 723 GCs, 3.54 → 3.64%). The count is more
  sensitive to the seed than the total volume: the extra GCs are mostly small and dim.
- Smooth fields in steps 2–5 are computed on a coarse grid and upsampled by block replication, which leaves small
  steps near the tissue edge; a trilinear upsampling is a possible improvement (not yet applied).

## Performance

Measured with the headless front end on a 16-core Linux workstation, CPU only, OME-Zarr level 1 (M434F: 902 × 1280 ×
1080 voxels, 1.25 G voxels per channel). All speed-ups give **bit-for-bit identical** labels (checked against the
previous code on both samples and in `tests/lib/test_parallel.py`).

| | Before | Now |
|---|---|---|
| M434F, whole run | killed (out of memory, > 85 GB) | 384 s, 36 GB peak |
| T1014F, whole run | ~380 s | 206 s |
| Read + bin (M434F) | 44 s | 4 s |
| Steps 2–5, feature (360 M-voxel sub-volume) | 218 s | 24 s |
| Steps 6–8, objects (M434F) | 243 s | 70 s |

What changed:

- **Zarr / parallel reads**: OME-Zarr (and memory-mapped TIFF) slabs are read on a thread pool and written straight
  into preallocated volumes (`runner.segment_binned(parallel_reads=True)`, set by the headless front end). arivis
  keeps serial reads: its IPC connection is not thread-safe.
- **Coarse fields stay coarse**: `ops.local_mean_coarse` bins `vol × w` per z-chunk and returns the coarse field;
  steps 2–5 upsample it per chunk inside fused, threaded passes, so no full-size support/field copies or temporaries
  are made.
- **Objects without full-volume bookkeeping**: `ops.hysteresis_objects` replaces hysteresis + fill holes + label +
  size filter (one 6-connected label, then work per 26-connected group); the core hysteresis runs per loose object
  (`ops.core_labels`); regrowth and the shape check run per object on a thread pool.

Where the time goes now (M434F): tissue mask ~65–105 s (depends on machine load), smoothing ~40 s, steps 3–5 ~100 s,
steps 6–8 ~70 s.

**GPU (next).** The CPU path is complete; `gaussian_filter_p` and the surface erosion already run on CUDA when cupy is
present. The next GPU candidates are the full-volume `ndi.label` calls (tissue mask, hysteresis) and the distance
transforms (`cupyx.scipy.ndimage` has `label` and `distance_transform_edt`). The headless env (Python 3.12) has no
cupy yet; it needs a `headless-gpu` feature with cupy 13. Not done yet: on 2026-10-17 both available GPU machines
(this workstation and kirpc602) reported an NVIDIA driver/library version mismatch and need a reboot.
