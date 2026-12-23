# Method `gc_subtraction`

The method in one sentence: subtract the matched reference channel from the GC channel, keep what stands out locally, and
keep only blob-like objects. This page explains each step; you do not need it to run the pipeline
([guide](../index.md)). Code: `src/gcseg/methods/gc_subtraction.py`, with helpers in `src/gcseg/ops.py`.

The paper uses seed 4 and a minimum volume of 3 x 10<sup>5</sup> µm³; this page shows the method defaults
([Reproduce the paper](../reproduce-paper.md)).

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

Each step below shows its XY maximum-intensity projection (MIP over Z) of one spleen, made with the same functions
as the method (`step0` = input: GC channel green, reference magenta).

<img src="img/gc_subtraction/step0_input.png" width="320" alt="Step 0: input channels, XY projection">

1. **Tissue mask**: Otsu threshold on the log of both channels, largest component, holes filled:
   $T = \mathrm{fill}\big(\mathrm{largest}\{\log(1 + G_{10} * (g + r)) > t_{\mathrm{Otsu}}\}\big)$.
   Its volume $V_T$ is the spleen volume used for "GC volume relative to spleen".

   <img src="img/gc_subtraction/step1_tissue.png" width="320" alt="Step 1: Tissue mask, XY projection">

2. **Channel normalisation**: subtract each channel's background $b$ (median outside $T$) and smooth
   (`Smoothing sigma` $\sigma_s$ = 7 µm): $s_g = G_{\sigma_s} * (g - b_g)$, $s_r = G_{\sigma_s} * (r - b_r)$.
   Then fit a *local* gain over reference-bright tissue $w_k = T \wedge (s_r > Q_{0.5}(s_r))$
   (`Gain fit quantile` 0.5, `Gain sigma` $\sigma_k$ = 60 µm):

   ```math
   k = \frac{\langle s_g \rangle_{\sigma_k, w_k}}{\langle s_r \rangle_{\sigma_k, w_k}}
   ```

   <img src="img/gc_subtraction/step2_gain.png" width="320" alt="Step 2: Local gain k, XY projection">

3. **Excess fraction** (`Level sigma` $\sigma_L$ = 150 µm), about 0 in tissue and follicles, high in GCs:

   ```math
   e = \frac{s_g - k\,s_r}{\max\!\big(\langle s_g \rangle_{\sigma_L, T},\; L_0\big)}
   ```

   with the floor $L_0$ = 5% of the median level over $T$.

   <img src="img/gc_subtraction/step3_excess.png" width="320" alt="Step 3: Excess fraction e, XY projection">

4. **Masked local background removal** (`Background sigma` $\sigma_b$ = 100 µm, `Background peak cap` $c$ = 0.3),
   two passes; the second excludes every voxel the first one found above the cap:

   ```math
   e' = e - \langle e \rangle_{\sigma_b,\, w_b}, \qquad w_b = T \wedge (e' \le c)\ \text{(from the previous pass)}
   ```

   A broad diffuse ch2 glow (e.g. in the central cavity of a spleen) cancels; a compact GC is excluded from the average
   and keeps its height. $\sigma_b = 0$ turns it off.

   <img src="img/gc_subtraction/step4_background.png" width="320" alt="Step 4: Background removed e', XY projection">

5. **Local contrast** (`Local contrast sigma` $\sigma_c$ = 150 µm), a local z-score against the spread of the
   non-peak tissue $w_c = T \wedge (e' \le c)$:

   ```math
   z = \frac{e'}{\max\!\big(\sqrt{\langle e'^2 \rangle_{\sigma_c, w_c}},\; \epsilon\big)}
   ```

   with $\epsilon$ = 20% of the median spread. $\sigma_c = 0$ = off (thresholds are then on $e'$, ~0.5 / 0.3).

   <img src="img/gc_subtraction/step5_zscore.png" width="320" alt="Step 5: Local z-score z, XY projection">

6. **3D hysteresis** inside the tissue minus a rim (`Edge margin` $m$ = 30 µm):
   $M = \mathrm{fill}\big(\mathrm{hyst}(z;\ \text{grow } 2,\ \text{seed } 5)\big) \cap T_{\ominus m}$,
   labelled, objects below `Min volume` (30000 µm³) dropped.

   <img src="img/gc_subtraction/step6_hysteresis.png" width="320" alt="Step 6: Hysteresis objects, XY projection">

7. **Core regrowth** (`Core grow threshold` 3, `Regrow distance` $D$ = 30 µm): a stricter hysteresis
   $C = \mathrm{hyst}(z;\ 3,\ 5)$ gives each GC's core $C_i$. Each core is re-grown into $M$ by at most $D$:

   ```math
   O_i = \text{part of } \{x \in M : d(x, C_i) \le D,\ C_i \text{ nearest}\} \text{ connected to } C_i
   ```

   A GC's sharp edge is restored, while long low-contrast tails, sheets and bridges that grow 2 attaches to it are
   cut. 0 = off.

   <img src="img/gc_subtraction/step7_regrow.png" width="320" alt="Step 7: Regrown cores, XY projection">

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

   <img src="img/gc_subtraction/step8_shape.png" width="320" alt="Step 8: Final GCs after shape check, XY projection">

9. **Maximum volume** (optional, 0 = no limit) on the final objects.

Readouts per sample: number of GCs $N$, per-GC volumes $V_i$, total $\sum_i V_i$, and the fraction
$\sum_i V_i / V_T$ of the spleen.

A mismatch between mode and thresholds is refused (z-score values with local contrast off, or the reverse, or a core
threshold outside grow..seed), so inconsistent settings fail loudly instead of segmenting all tissue.

All thresholds are unitless or in µm and the voxel size is taken from the data, so results do not depend on the
analysis grid. Heavy steps are multi-threaded and match the serial code exactly.

## Parameters

| Name (GC Studio) | Key | Default | Level |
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

`pixi run gcseg list` prints the full descriptions and ranges. To change them, see [Tune the settings](../guide/2-tune.md).

## Why steps 7–8

With only steps 1–6, the grow-2 mask attached mm-long ribbons and sheets to real GCs. These came from rims along the
tissue surface, from tissue zones where the gc/ref ratio changes (a plateau of z ≈ 2–3 with a sharp edge), and from
light-sheet streaks. Real GCs are compact, reach z > 8 and have sharp edges into the dark follicle.

| Sample | Version | GCs | Total GC volume | GC / spleen | Median GC volume |
|---|---|---|---|---|---|
| Spleen A | steps 1–6 | 476 | 0.57 mm³ | 0.65% | 0.0006 mm³ |
| Spleen A | steps 1–9 | 416 | 0.34 mm³ | 0.38% | 0.0006 mm³ |
| Spleen B | steps 1–6 | 588 | 2.54 mm³ | 3.84% | 0.0025 mm³ |
| Spleen B | steps 1–9 | 606 | 2.34 mm³ | 3.54% | 0.0025 mm³ |

On spleen A, 24 non-blob objects held 36% of the total GC volume before the fix. The median GC size is unchanged, so
the removed volume was the ribbons, not real GCs.

## Known limits

- Neighbouring GCs that touch can be counted as one object, and not all of these are flagged. This lowers the count and
  raises the largest volumes, but hardly changes the total GC volume. Check the largest objects in `montage/`.
- A few very small GCs (< ~50 µm across) that are part of a non-compact object can be lost in step 8.
- A few bead-sized objects can remain along a bright tissue rim.
- Faint GCs in dark follicles may need a lower seed: some real GCs only reach z ≈ 3–4 and are never seeded at 5.
  The paper
  therefore uses `seed: 4` (with otherwise default settings, spleen A goes from 416 to 591 GCs and from 0.38 to 0.45% of
  spleen; spleen B from 605 to 723 GCs and from 3.54 to 3.64%). The count is more
  sensitive to the seed than the total volume: the extra GCs are mostly small and dim.
- Smooth fields in steps 2–5 are computed on a coarse grid and upsampled by block replication, which leaves small
  steps near the tissue edge; a trilinear upsampling is a possible improvement (not yet applied).

## Speed and memory

A whole spleen of 902 × 1280 × 1080 voxels (after 2x binning) takes 6 minutes and 36 GB of memory at peak on 16 CPU cores,
measured for reading and segmentation. Smooth fields are computed on a coarse grid and objects are processed one by one on
several threads; the tests check the threaded steps against serial code.
