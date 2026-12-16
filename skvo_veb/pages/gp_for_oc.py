# --- Documentation Content ---
GP_HELP_MARKDOWN = """

# Lightcurve Extrema Modeller (Gaussian Process regression)

## What this tool does
This tool models a selected fragment of a light curve and determines the time of a minimum or maximum, 
together with its uncertainty.

Instead of fitting a fixed function (e.g. parabola), it builds a **smooth probabilistic model** 
of the data using a **Gaussian Process (GP)**.  
In practice, this means:
- the model adapts to the actual shape of the light curve,
- it handles uneven sampling and gaps naturally,
- it accounts for observational noise.

You can think of it as drawing a smooth curve through the data, while also estimating how uncertain that curve is.

---

## When to use it
This method is useful when:
- the extremum is not perfectly symmetric,
- the data are noisy,
- there are gaps or irregular cadence,
- simple polynomial fits give unstable or biased results.

---

## How the model behaves
The model is controlled by a few parameters that define how "flexible" or "smooth" the curve is, 
and how much it trusts the data.

Internally, we use a kernel of the form:

`ConstantKernel (Amplitude) × [Matern(ν = 2.5) OR RBF]`

You do not need to work with this directly — the parameters below are the practical controls.

---

## Parameters

**GUESS_SIGMA**

If enabled, the model ignores provided uncertainties and estimates noise from the data scatter (MAD). 
Use this if errors are missing or clearly unreliable. (TBD)

---

**ASSUMED_NOISE_SCALE**

A handy "trust factor" for measurement noise.
Encodes your own judgement about whether the provided (or guessed) errors are trustworthy. Applied as
a multiplier to both guessed noise and provided observation errors: `effective error = original error × ASSUMED_NOISE_SCALE`.

This is not a cosmetic dial — it's how you feed the model information it cannot get from the data alone.
Two visual symptoms tell you which way to move it:

- **Fit looks saw-toothed / chases individual points** → the assumed noise is too small for the model
  to trust its own smoothness. Increase the value — this raises the effective error and removes the
  wiggle by letting the fit lean on more points at once.

- **Fit looks blunt/shallow, doesn't reach the visible extremum, or the error-bar fence obscures the
  feature itself** → the assumed noise is too large. Decrease the value.

*Caveat:* if you find yourself needing extreme values to get a sane-looking fit, check first whether
`LENGTH_SCALE` bounds (below) are fighting this parameter for the same job -- the two are not
interchangeable and correcting one with the other can mask what's actually wrong.

---

**LENGTH_SCALE (MIN / INIT / MAX)**

Controls the smoothness in time (x-axis).

- *INIT*: initial guess (≈ half of a typical feature width)  
- *MIN*: prevents the model from diving into individual noise spikes 
- *MAX*: prevents the model from becoming so stiff it misses the peak.

Practical tuning:
- Fit is too wiggly --> increase values  
- Fit is too smooth --> decrease values

**On sparsely-covered features:** for extrema with too few points to constrain a scale on their own, 
we sometimes import a scale learned from well-covered cycles of the *same* light curve, narrowing 
MIN/MAX around it rather than fitting freely. With very few points, a freely-fit scale can lock onto 
a value that fits those points well but has nothing to do with the real shape of the feature. 
Borrowed shape information from the same star is usually more trustworthy than what a handful of points can tell you on their own.

The trade-off: the reported timing uncertainty for such an extremum reflects noise only, conditional on 
the imported shape — it does **not** include how much the answer would shift if that imported shape is 
itself slightly wrong for this particular cycle. **Any extremum where the fitted scale sits at (or 
against) its MIN/MAX bound is flagged in the output** as scale-constrained, precisely because its 
uncertainty is of this weaker, conditional kind rather than a locally-estimated one.

---

**SIGNAL AMPLITUDE (MIN / INIT / MAX)**

Controls the vertical "headroom" (y-axis).
Since we work with normalised flux, the amplitude represents how far the GP can swing from the baseline.

- *Too low*: The model may "clip" and fail to reach the true top of a sharp peak;
- *Too high*: The model might become unstable and create non-physical vertical swings.

---

**KERNEL TYPE**

- *Matern (ν=2.5)*: twice differentiable, physically realistic;
- *RBF*: (Radial Basis Function): infinitely smooth. Best for very rounded, geometric features, 
   but can sometimes be too stiff for real data.

---

**EXTREMA_MODE**

Select what to detect:
- `min` — minima (eclipses)  
- `max` — maxima (peaks)

**MAX HALF-WIDTH**

Optional. If a marked interval is wider than twice this value (days), that interval is trimmed to ± the cap around its midpoint. Narrower intervals are left unchanged. Leave empty to use every marked interval as drawn.

---

## How the extremum and its uncertainty are computed

1. **Best estimate**  
   The extremum is taken from the smooth model curve (the GP mean).

2. **Uncertainty**  
   The model generates many possible light curves consistent with the data.  
   The extremum is measured for each of them.

3. **Final error**  
   The spread of these extrema gives the uncertainty in time.

4. **Constrained-scale flag**  
   If `LENGTH_SCALE` was imported/narrowed rather than freely fit (see above) and the optimiser sits at 
   its bound, the extremum is marked accordingly. Its quoted uncertainty should be read as noise-only, 
   not as including shape uncertainty.

We hope this approach naturally accounts for noise, sampling, and shape of the feature — and where it 
can't, we try to say so rather than hide it in a single number.

---

## If you are curious how it works

### What is a Gaussian Process

A Gaussian Process (GP) is a way to describe **a whole family of possible curves** that could pass 
through your data. (**Note:** It does not fit the data with a Gaussian-shaped function; 
the term "Gaussian" refers to the underlying use of the Normal distribution to calculate probabilities).

Instead of choosing a fixed formula (like parabola, spline, etc.), we assume:
> “The true lightcurve is one of many smooth functions consistent with the observations.”

The model does not try to find *the* curve.  
It assigns a **probability to every possible curve**, favouring those that:
- pass near the data points,
- remain reasonably smooth (determined by your **length scale**),
- respect the assumed noise level.

### Visualising the "Family of Curves"
To turn this abstract probability into a concrete measurement, we look at the "Posterior Samples".

<img src="assets/samples.png" style="width:100%; max-width:600px; display:block; margin:auto;"/>

As you can see in the image above, the GP isn't just one particular curve. 
We draw three hundred of these "valid" realisations from the model. 
Each one is a smooth function that fits your data but has a slightly different peak position 
(marked by the red dots).
The "Peak JD" you see in the results is the extremum of the Blue Mean Curve.
We calculate the Standard Deviation (σ) of all the sampled peak positions (the red dots). 

---

### Why “Gaussian”?
The term *Gaussian* refers to how uncertainties are described.

For any set of time points, the model assumes that the flux values follow a **multivariate normal distribution**.  
In simpler terms:
- each point has an uncertainty,
- nearby points are **correlated** (they tend to vary together),
- this correlation is described in a mathematically convenient way.

This assumption makes the problem tractable and stable, while still being flexible enough for real light curves.

---

### What is actually being modeled?
The key idea is not the curve itself, but **how points are related to each other**.

We define:
- how strongly two observations are connected depending on their time separation,
- how smooth the curve should be,
- how much noise is present.

From this, the GP builds a smooth curve that:
- follows large-scale structure,
- ignores random scatter,
- adapts to asymmetry and irregular sampling.

The result is:
- a most probable curve (the mean),
- and a full description of uncertainty around it.

---

### Implementation
This tool uses the `GaussianProcessRegressor` from the  
`sklearn.gaussian_process` module in Python.

---

## References
- **Pedregosa et al. (2011):** [Scikit-learn: Machine Learning in Python]
(https://jmlr.csail.mit.edu/papers/v12/pedregosa11a.html), JMLR 12, pp. 2825-2830. 
Specifically the `GaussianProcessRegressor` module.
- **Rasmussen & Williams (2006):** [Gaussian Processes for Machine Learning]
(http://www.gaussianprocess.org/gpml/), MIT Press. (The "Bible" of GPs).
"""

PAGE_ABOUT_MARKDOWN = """
# Lightcurve Extrema Modeller

This page times minima (or maxima) on a light curve and plots O-C against a trial ephemeris.

Work from the top: load the light curve and mark intervals; time each extremum with a Gaussian Process, MAVKA, or a local parabola and keep the measurements you trust; then plot O-C (observed minus calculated times) and apply cycle corrections if a cycle has slipped.

Use About for this overview. Each accordion has its own help for that step.

"""

LC_INTERVALS_HELP_MARKDOWN = """

## Supported lightcurve file formats

Upload uses the **same ingest path** as the TESS lightcurve page: VOTable (`.vot`), CSV, ECSV, and `.dat`.

### `.dat` comment headers (ASCII)

For **`.dat` files only**, you may include metadata in ``#`` comment lines (case-insensitive):

| Pattern | Meaning |
|---------|---------|
| ``JD0 = <value>`` | Time origin added to the time column to obtain absolute Julian Date (default **0** if omitted). |
| ``MAG0 = <value>`` | Reference magnitude for this lightcurve. A missing flux zero point stays missing. Shared by prep and all timers. |
| ``PERIOD = <value>`` | Folding period in days (populates the **P** field after upload). |
| ``EPOCH = <value>`` | Reference epoch in the same units and scale as the time column (populates **__PAGE_EPOCH_ADDON__**; combined with ``JD0`` when forming absolute JD). |
| ``FILTER=`` / ``BAND=`` | Filter or band label stored in metadata. |

You may also put a **header comment** whose words match the column count (e.g. ``# jd mag mag_err``). Otherwise columns default to time, magnitude, and magnitude error by position.

The GP fit works on **normalised flux**; timing (JD) is what matters for O-C. The y-axis in fit panels is not labelled with physical flux units (Jy or e/s).

See also the project document ``docs/dat_lightcurve_comments.md``.
"""

MAVKA_HELP_MARKDOWN = """
## About the MAVKA minima-timing tool

The underlying method was developed by **I. L. Andronov**, together with co-authors, as a statistically optimal approach to determining the **phenomenological** parameters of light-curve extrema — that is, parameters describing the *shape* of an eclipse or minimum as observed, without assuming an underlying physical (geometric or radiative) model of the star system.

The light curve is fitted piecewise: a smooth central function covers the region around the extremum, and — where the shape requires it — separate "wing" functions cover the branches on either side, joined at one or two **knots** (transition points between the pieces). The knot positions are not fixed in advance; they are solved for as part of the fit, together with the timing and depth of the minimum.

Four fitting methods are available:

- **Asymptotic Parabola (AP)** - a single smooth, gently rounded curve for typical minima.
- **Wall-Supported Asymptotic Parabola (WSAP)** - for minima with a flat or near-flat base (e.g. total eclipses). The wings are modelled with a power-law exponent of **1.5**, which is not an arbitrary numerical choice: it is the theoretically expected rate at which the eclipsed area — and hence the flux — changes near the moment of first/last contact between two circular stellar disks (see 2, and 3). (In the special case of two stars of equal radius, the exponent at inner contact reduces to 1, i.e. a straight line.)
- **Wall-Supported Line (WSL)** - for minima with a genuinely flat base and steep, straight sides, using the same 1.5-power "wall."
- **Two-line fit (A)** — a simpler method for sparse or noisy data, approximating the branches as two straight lines meeting near the minimum.

The tool reports the time of minimum with its formal uncertainty, the magnitude (depth) at minimum, and — where applicable — the eclipse duration, together with a plot of the fit for visual verification.

**Max half-width** is optional. If a marked interval is wider than twice this value (days), that interval is trimmed to ± the cap around its midpoint. Narrower intervals are left unchanged. Leave empty to use every marked interval as drawn.

## Acknowledgements

The MAVKA method was developed by Kateryna Andrych, Ivan Andronov, and Lidia Chinarova (and co-authors) for the statistically optimal determination of phenomenological parameters of light-curve extrema. This implementation builds on the open-source Python realisation of the method by Maxim Pyatnytskyy. We gratefully acknowledge the authors of both the original algorithm and its Python implementation.

**If you use results obtained with this tool, please cite** the original MAVKA method paper and, where the WSAP or WSL methods are used, the paper introducing the "wall-supported" functions. If you use this specific implementation, please also acknowledge the Python code.

## References

1. Marsakova, V. I., Andronov, I. L. 1996, *Odessa Astronomical Publications*, 9, 127.
2. Andronov, I. L. 2012, *Astrophysics*, 55, 536. DOI: [10.1007/s10511-012-9259-0](https://doi.org/10.1007/s10511-012-9259-0)
3. Andrych, K. D., Andronov, I. L., Chinarova, L. L. 2018, *Statistically Optimal Modeling of Flat Eclipses and Exoplanet Transitions. The "Wall-Supported Polynomial" (WSP) Algorithms*. arXiv: [1712.05030](https://arxiv.org/abs/1712.05030)
4. Andronov, I. L., Tkachenko, M. G. 2013, *Odessa Astronomical Publications*, 26, 204.
5. Andrych, K. D., Andronov, I. L., Chinarova, L. L. 2020, *MAVKA: Program of Statistically Optimal Determination of Phenomenological Parameters of Extrema. Parabolic Spline Algorithm and Analysis of Variability of the Semi-Regular Star Z UMa*, *Journal of Physical Studies*, 24, article 1902. DOI: [10.30970/jps.24.1902](https://doi.org/10.30970/jps.24.1902)
6. Pyatnytskyy, M. *lc_approx*: Python implementation of MAVKA light-curve approximation methods. [github.com/mpyat2/lc_approx](https://github.com/mpyat2/lc_approx)
"""

PARABOLA_HELP_MARKDOWN = """
## About the parabola ToM tool

This accordion fits a **local quadratic** on each marked interval and takes the vertex as the time of extremum (ToM). The interval **is** the fit window: every finite point inside those Julian Dates enters the least-squares fit, unless a max half-width is set and that interval is wider than twice the cap, in which case only ± the cap around the midpoint is used. The time origin is the interval midpoint.

Use it when the extremum is well described by a simple parabola on the raw points — typically a rounded, well-sampled eclipse or peak that does not need MAVKA's piecewise wings or a Gaussian Process.

## What is fitted

Astropy ``Polynomial1D`` (degree 2) with ``LinearLSQFitter`` and a required coefficient covariance. The vertex ``t = t_mid - c1 / (2 c2)`` is kept only when:

- at least five finite points lie in the fit window;
- the curvature sign matches the requested min/max in the current Magnitudes/Flux view (a magnitude minimum is an eclipse: ``c2 < 0``; a flux minimum has ``c2 > 0``);
- the vertex lies inside the fit window;
- a formal ``σ(t)`` can be propagated from the ``(c0, c1, c2)`` covariance (see below).

Failed intervals become review cards with the reason; they do not stop the batch.

## How σ(ToM) is calculated

The quoted uncertainty is a **formal, linearised** error from the parabola coefficients. It is **not** a bootstrap, a GP posterior spread, or an invented default.

Time is centred on the interval midpoint ``t_mid``, and the fit is

``y = c0 + c1 Δt + c2 Δt²``  with  ``Δt = t − t_mid``.

The ToM is the vertex ``t_ToM = t_mid − c1 / (2 c2)``. Astropy ``LinearLSQFitter`` (with ``calc_uncertainties=True``) returns the ``3×3`` covariance of ``(c0, c1, c2)``. That matrix is the inverse of ``AᵀA``, scaled by the residual sum of squares over ``N − 3`` (ordinary residual variance). ``σ(t)`` is then the first-order propagation

``σ(t) = sqrt( J · Cov · Jᵀ )``,

where ``J = ( 0,  −1/(2 c2),  c1 / (2 c2²) )`` is the gradient of ``−c1/(2 c2)`` with respect to ``(c0, c1, c2)``. Because ``t_mid`` is fixed, this is also ``σ(t_ToM)`` in days. Review cards show it in seconds; compact export and O-C keep days.

**Inverse-variance weights off (default).** Photometric error bars are not used. The scale of ``σ(t)`` comes from how far the in-window points scatter about the fitted parabola.

**Inverse-variance weights on.** Each in-window point is weighted by ``1/σ²`` in the least-squares fit, so points with smaller photometric errors pull harder. The same residual-scaled covariance is then propagated as above. If uncertainties are missing, or any in-window point lacks a finite positive error, that card fails rather than quoting an unweighted ``σ(t)``.

If the fitter does not return a covariance, or the propagated variance is not a finite positive number, the interval fails. No ``σ(t)`` is invented. The magenta band on the fit plot is ``±σ(t)``.

This formal error assumes the parabola is an adequate local model and that the linearisation around the vertex is fair. It does not include uncertainty from a poorly chosen window, from a max-half-width cap, or from the wrong extremum kind.

## Controls

**Search extrema** — troughs (min) or peaks (max) in the current Magnitudes/Flux view from accordion 1.

**Inverse-variance weights** — when on, each in-window point is weighted by ``1/σ²``. If uncertainties are missing, or any in-window point lacks a finite positive error, that card fails rather than silently fitting unweighted.

**Max half-width** — optional. If a marked interval's half-width is larger than this value (days), that interval is trimmed to ± the cap around its midpoint. Narrower intervals are left unchanged. Leave empty to use every marked interval as drawn.

Mag/Flux is the prep toggle in accordion 1; this tool does not convert domains itself.

## Export

Compact ToM ``.dat`` (JD and σ in days) matches the GP and MAVKA files that O-C can read.
"""

# One row per workflow accordion. The factory reads only these keys.
# Page-level About (PAGE_ABOUT_MARKDOWN) is a separate modal, not in this table.
_ACCORDION_HELP_SPECS = (
    {
        "index": "lc",
        "title": "Lightcurve and intervals",
        "modal_title": "Lightcurve and intervals",
        "markdown": LC_INTERVALS_HELP_MARKDOWN,
        "allow_html": False,
        "close_label": "Close",
        "size": "xl",
    },
    {
        "index": "gp",
        "title": "Gaussian Process",
        "modal_title": "Description",
        "markdown": GP_HELP_MARKDOWN,
        "allow_html": True,
        "close_label": "Stop talking!",
        "size": "xl",
    },
    {
        "index": "mavka",
        "title": "MAVKA",
        "modal_title": "MAVKA",
        "markdown": MAVKA_HELP_MARKDOWN,
        "allow_html": False,
        "close_label": "Close",
        "size": "xl",
    },
    {
        "index": "parabola",
        "title": "Parabola",
        "modal_title": "Parabola",
        "markdown": PARABOLA_HELP_MARKDOWN,
        "allow_html": False,
        "close_label": "Close",
        "size": "xl",
    },
    {
        "index": "oc",
        "title": "O-C",
        "modal_title": "O-C",
        "markdown": "Help for O-C",
        "allow_html": False,
        "close_label": "Close",
        "size": "md",
    },
)
_ACCORDION_HELP_BY_INDEX = {spec["index"]: spec for spec in _ACCORDION_HELP_SPECS}
ACCORDION_LC_ITEM_ID = "accordion-lc"

import dash

# import diskcache
from dash import (
    dcc,
    html,
    Input,
    Output,
    State,
    ALL,
    MATCH,
    callback_context,
    callback,
    no_update,
    clientside_callback,
    ClientsideFunction,
)
from dash.exceptions import PreventUpdate
import dash_bootstrap_components as dbc
import plotly.graph_objects as go

import base64
import io
import json
import logging
import math
import traceback
import uuid

import numpy as np

from skvo_veb.utils.lc_bridge import (
    column_choice_message,
    curvedash_from_transport_json,
    export_curvedash,
    format_user_upload_error,
    get_intervals_from_phase,
)
from skvo_veb.components.column_choice import (
    N_COLUMN_CHOICE_OUTPUTS,
    changed_control,
    column_choice_controls,
    column_choice_ids,
    column_choice_outputs,
    column_choice_payload,
    column_request,
)
from skvo_veb.utils.my_tools import PipeException
from skvo_veb.utils.gp.prep_phase_plot import (
    EXTENDED_PHASE_XMAX,
    EXTENDED_PHASE_XMIN,
    assert_phase_intervals_not_duplicates,
    build_extended_phase_plot_arrays,
    build_extended_phase_plot_arrays_from_phi,
    merge_overlapping_phase_segments,
    phase_vrect_bounds_extended,
    phase_vrect_bounds_extended_quadratic,
    validate_extended_phase_selection,
)
from skvo_veb.utils.gp.quadratic_fold import (
    FOLD_EPHEMERIS_CONSTANT,
    FOLD_EPHEMERIS_QUADRATIC_OC,
    get_intervals_from_phase_quadratic,
    phases_from_quadratic_oc,
)
from skvo_veb.utils.gp.prep_interval_bands import (
    build_unfolded_interval_pick_payload,
    interval_shape_name,
    intervals_without_marked_indices,
    prep_interval_band_shape,
)

from skvo_veb.utils.gp import (
    GUESS_SIGMA,
    LEN_MIN,
    gp_peak_pipeline,
    KERNEL_TYPE,
    EXTREMA_MODE,
    guess_length_scale,
    AMPLITUDE_INIT,
    AMPLITUDE_MIN,
    AMPLITUDE_MAX,
    DEFAULT_FLOAT_PARAMS,
    pack_uploaded_lightcurve_with_choice,
    decode_gp_flux_arrays,
    slice_gp_flux_arrays,
    figure_from_gp_observations,
    figure_from_gp_result,
)
from skvo_veb.utils.gp.export import (
    gp_compact_extrema_download_name,
    gp_suggested_intervals_stem,
    gp_suggested_timing_stem,
)
from skvo_veb.utils.lc_export import (
    apply_export_ephemeris,
    intervals_export_download_name,
    lc_export_download_name,
    suggested_lc_export_stem,
)
from skvo_veb.utils.gp.flux import empty_interval_indices
from skvo_veb.utils.gp.manual_detrend import apply_manual_linear_detrend
from skvo_veb.utils.gp.results_export import (
    format_compact_extrema_dat,
    scale_limit_flag,
)
from skvo_veb.utils.gp.review_cache import load_gp_review_run, save_gp_review_run
from skvo_veb.utils.gp.review_page import (
    build_review_store_payload,
    render_review_page,
    review_page_label,
    serialise_review_entry,
    success_badge_specs,
)
from skvo_veb.utils.gp.config import build_gp_float_params
from skvo_veb.utils.gp.run_control import (
    clear_gp_batch_stop,
    gp_batch_stop_requested,
    request_gp_batch_stop,
)
from skvo_veb.utils.gp.live_page import (
    build_live_page_slot_children,
    live_progress_label,
    live_slot_waiting,
    live_visible_page_for_done_count,
)
from skvo_veb.utils.mavka import (
    DEFAULT_EXTREMA_MODE,
    DEFAULT_METHOD,
    MAXIMA_NOT_AVAILABLE,
    METHOD_OPTIONS,
    figure_from_mavka_observations,
    figure_from_mavka_result,
    fit_interval as mavka_fit_interval,
    slice_interval_photometry,
)
from skvo_veb.utils.mavka.export import (
    format_compact_extrema_dat as format_mavka_compact_extrema_dat,
    mavka_compact_extrema_download_name,
    mavka_suggested_timing_stem,
)
from skvo_veb.utils.mavka.live_page import (
    build_live_page_slot_children as build_mavka_live_page_slot_children,
    live_progress_label as mavka_live_progress_label,
    live_slot_waiting as mavka_live_slot_waiting,
    live_visible_page_for_done_count as mavka_live_visible_page_for_done_count,
)
from skvo_veb.utils.mavka.review_cache import (
    load_mavka_review_run,
    save_mavka_review_run,
)
from skvo_veb.utils.mavka.review_page import (
    build_review_store_payload as build_mavka_review_store_payload,
    render_review_page as render_mavka_review_page,
    review_entry_from_fit as mavka_review_entry_from_fit,
    review_page_label as mavka_review_page_label,
    serialise_review_entry as serialise_mavka_review_entry,
)
from skvo_veb.utils.mavka.run_control import (
    clear_mavka_batch_stop,
    mavka_batch_stop_requested,
    request_mavka_batch_stop,
)
from skvo_veb.utils.parabola_tom import (
    DEFAULT_EXTREMA_MODE as PARABOLA_DEFAULT_EXTREMA_MODE,
    DEFAULT_USE_WEIGHTS as PARABOLA_DEFAULT_USE_WEIGHTS,
    figure_from_parabola_observations,
    figure_from_parabola_result,
    fit_interval as parabola_fit_interval,
)
from skvo_veb.utils.parabola_tom.export import (
    format_compact_extrema_dat as format_parabola_compact_extrema_dat,
    parabola_compact_extrema_download_name,
    parabola_suggested_timing_stem,
)
from skvo_veb.utils.parabola_tom.live_page import (
    build_live_page_slot_children as build_parabola_live_page_slot_children,
    live_progress_label as parabola_live_progress_label,
    live_slot_waiting as parabola_live_slot_waiting,
    live_visible_page_for_done_count as parabola_live_visible_page_for_done_count,
)
from skvo_veb.utils.parabola_tom.review_cache import (
    load_parabola_review_run,
    save_parabola_review_run,
)
from skvo_veb.utils.parabola_tom.review_page import (
    build_review_store_payload as build_parabola_review_store_payload,
    render_review_page as render_parabola_review_page,
    review_entry_from_fit as parabola_review_entry_from_fit,
    review_page_label as parabola_review_page_label,
    serialise_review_entry as serialise_parabola_review_entry,
)
from skvo_veb.utils.parabola_tom.run_control import (
    clear_parabola_batch_stop,
    parabola_batch_stop_requested,
    request_parabola_batch_stop,
)
from skvo_veb.utils.oc.compute import (
    SECONDS_PER_DAY,
    absolute_jd_to_display_mjd,
    at_mjd_from_oc_click,
    compute_step1_oc,
    cycle_shifts_from_store,
)
from skvo_veb.utils.oc.export import (
    format_oc_dat,
    oc_default_export_stem,
    oc_default_export_stem_for_source,
    oc_export_download_name,
)
from skvo_veb.utils.oc.period_correct import (
    FIT_RANGE_DISABLED,
    build_fit_range_store,
    correct_period_from_oc_payload,
    cycle_range_from_relayout,
    mask_by_cycle_range,
    normalize_fit_range,
)
from skvo_veb.utils.oc.tom_io import (
    append_upload_store,
    new_upload_store,
    parse_compact_tom_contents,
    toms_from_review_store,
    upload_summary_text,
    uploaded_toms_from_store,
)
from skvo_veb.utils.gp.plot_data import (
    folding_metadata_from_transport,
    apply_folding_metadata_to_transport,
    transport_revision_token,
    unpack_json_for_gp_plot,
)
from skvo_veb.utils.lc_intervals import (
    format_interval_display_pair,
    format_interval_display_pairs,
    format_intervals_download,
    load_intervals,
)
from skvo_veb.utils.gp.working_window import (
    build_working_window_store,
    transport_json_for_prep_export,
)
from skvo_veb.utils.lc_working_window import (
    WORKING_WINDOW_DISABLED,
    apply_half_width_cap,
    filter_plot_arrays_by_jd_window,
    interval_overlaps_jd_window,
    jd_bounds_from_visible_plot,
    normalize_working_window,
    observation_jd_bounds_tuple,
    resolve_max_half_width_d,
)
from skvo_veb.utils.lc_config import (
    DEFAULT_EXPORT_FORMAT,
    EXPORT_FORMAT_OPTIONS,
    TIME_AXIS_DATE,
    TIME_AXIS_MJD,
    absolute_jd_from_display_epoch,
    display_epoch_offset,
)
from skvo_veb.utils.lc_figure import (
    absolute_jd_to_plot_x,
    apply_time_xaxis_format,
    time_axis_xaxis_title,
)
from skvo_veb.components.message import status_alert
from skvo_veb.components.photcal_editor import photcal_editor_body, photcal_field_ids
from skvo_veb.utils.gp.photcal_form import (
    apply_photcal_form_to_packet,
    photcal_form_values_for_packet,
)
from skvo_veb.utils.lc_config import METADATA_KEY_READINESS
from skvo_veb.utils.lc_readiness import readiness_message
from skvo_veb.components.upload_status import (
    register_upload_busy_clientside,
    upload_detail_collapse,
    upload_detail_id,
    upload_failure_detail,
    upload_placeholder,
    upload_slot,
    upload_status_chip,
)
from skvo_veb.utils.photcal_coherence import (
    format_photcal_warning_message,
    fill_missing_photcal_form_values,
)
from skvo_veb.components.extrema_modeller_appearance import (
    CARD_COL_WIDTH,
    MAVKA_PIECE_COLOURS,
    PAGE_DISPLAY_EPOCH_JD,
    PAGE_SIZE,
    PARABOLA_LINE_COLOUR,
    page_epoch_addon_label,
    page_time_label,
    to_page_time,
)
from skvo_veb.utils.lc_interaction import (
    apply_plot_relayout_ranges_to_figure,
    plot_x_to_jd,
)
from skvo_veb.utils.lc_session_cache import (
    generate_user_tab_id,
    has_cached_lc,
    read_page_blob,
    read_page_bytes,
    read_serialized_lc,
    write_page_blob,
    write_page_bytes,
    write_serialized_lc,
)
from skvo_veb.utils.page_session import SESSION_STORE

jd0 = PAGE_DISPLAY_EPOCH_JD
LC_INTERVALS_HELP_MARKDOWN = LC_INTERVALS_HELP_MARKDOWN.replace(
    "__PAGE_EPOCH_ADDON__",
    page_epoch_addon_label(),
)

logger = logging.getLogger(__name__)

GP_PAGE_NAMESPACE = "gp_for_oc"
# Session-cache blobs of the uploaded light curve: its raw bytes, and its name with
# the current column choice. A column switch reads the file again from here.
GP_UPLOAD_RAW_BLOB = "upload_raw"
GP_UPLOAD_CHOICE_BLOB = "upload_choice"
_GP_COLUMN_PREFIX = "gp"
_GP_COLUMN_IDS = column_choice_ids(_GP_COLUMN_PREFIX)

_LIVE_SLOT_PROGRESS_OUTPUTS = [
    Output({"type": "gp-live-slot", "index": i}, "children") for i in range(PAGE_SIZE)
]
_MAVKA_LIVE_SLOT_PROGRESS_OUTPUTS = [
    Output({"type": "mavka-live-slot", "index": i}, "children")
    for i in range(PAGE_SIZE)
]
_PARABOLA_LIVE_SLOT_PROGRESS_OUTPUTS = [
    Output({"type": "parabola-live-slot", "index": i}, "children")
    for i in range(PAGE_SIZE)
]
# Gaia Eclipsing Binary Catalog - IGEBC
dash.register_page(
    __name__,
    name="Extrema Modeller",
    order=9,
    title="Extrema modeller for O-C",
    description="Determination of individual extrema timings in a light curve",
    in_navbar=True,
    path="/gp",
)

params_float = DEFAULT_FLOAT_PARAMS
# # Initialize diskcache for background callbacks
# cache = diskcache.Cache("./cache")
# background_callback_manager = DiskcacheManager(cache)


def _bump_gp_lc_revision() -> str:
    """Returns a new revision token to trigger prep-plot rebuilds.

    Returns:
        str: UUID string.
    """
    return str(uuid.uuid4())


def _read_gp_transport_json(user_tab_id: str | None) -> str | None:
    """Returns cached GP transport JSON, or None when missing.

    Args:
        user_tab_id (str | None): Session cache key from ``SESSION_STORE``.

    Returns:
        str | None: Opaque VOLightCurve transport JSON, or ``None``.
    """
    if not user_tab_id:
        return None
    try:
        return read_serialized_lc(GP_PAGE_NAMESPACE, user_tab_id)
    except PipeException:
        return None


def _write_gp_transport_json(user_tab_id: str | None, transport_json: str) -> str:
    """Writes transport JSON to the session cache; returns the tab id used.

    Args:
        user_tab_id (str | None): Existing tab id, or ``None`` to mint one.
        transport_json (str): Opaque VOLightCurve transport JSON string.

    Returns:
        str: Tab id under which the payload was stored.
    """
    if user_tab_id is None:
        user_tab_id = generate_user_tab_id()
    write_serialized_lc(GP_PAGE_NAMESPACE, user_tab_id, transport_json)
    return user_tab_id


def _session_lc_filename(stored_name, upload_filename) -> str | None:
    """Prefers the session-stored light-curve name over the live upload widget.

    Args:
        stored_name: ``store-gp-lc-filename`` value.
        upload_filename: ``upload-lc.filename``, if any.

    Returns:
        str | None: Best available original file name.
    """
    if stored_name is not None and str(stored_name).strip():
        return str(stored_name)
    if upload_filename is not None and str(upload_filename).strip():
        return str(upload_filename)
    return None


def _session_intervals_filename(stored_status, upload_filename) -> str | None:
    """Prefers the session intervals chip name over the live upload widget.

    Args:
        stored_status: ``store-active-intervals-name`` payload.
        upload_filename: ``upload-intervals.filename``, if any.

    Returns:
        str | None: Best available intervals file name.
    """
    if isinstance(stored_status, dict):
        name = stored_status.get("name")
        if name is not None and str(name).strip():
            return str(name)
    if upload_filename is not None and str(upload_filename).strip():
        return str(upload_filename)
    return None


def _prep_display_switch_flags(stored) -> tuple[bool, bool]:
    """Resolves prep Show intervals registry / Show error bars from session store.

    Missing store or keys use the layout defaults: registry off, error bars
    off. Accepts legacy ``show_intervals`` as an alias of ``show_registry``.

    Args:
        stored: ``store-gp-prep-switches`` payload.

    Returns:
        tuple: ``(show_registry, show_errorbars)``.
    """
    if not isinstance(stored, dict):
        return False, False
    show_registry = stored.get("show_registry")
    if show_registry is None:
        show_registry = stored.get("show_intervals")
    show_errorbars = stored.get("show_errorbars")
    return (
        False if show_registry is None else bool(show_registry),
        False if show_errorbars is None else bool(show_errorbars),
    )


def _gp_click_help(
    help_id: str,
    title: str,
    body,
    *,
    placement: str = "bottom",
    label: str = "?",
    trigger_class_name: str = "lc-discovery-help-btn",
):
    """Builds a click-triggered help control and its popover (GP page).

    Args:
        help_id (str): Short slug for unique component ids.
        title (str): Popover header text.
        body: Popover body as a string or sequence of Dash components.
        placement (str): Bootstrap popover placement.
        label (str): Trigger text, ``?`` for a single control or e.g. ``TIPS``
            for a workflow guide.
        trigger_class_name (str): CSS classes on the help trigger element.

    Returns:
        tuple: ``(help_button, popover)`` components.
    """
    btn_id = f"gp_page_help_{help_id}_btn"
    pop_id = f"gp_page_help_{help_id}_popover"
    if not isinstance(body, (list, tuple)):
        body = [html.P(body, className="mb-0")]
    button = html.Strong(
        label,
        id=btn_id,
        role="button",
        tabIndex=0,
        className=trigger_class_name,
        **{"aria-label": f"Help: {title}"},
    )
    popover = dbc.Popover(
        [
            dbc.PopoverHeader(title),
            dbc.PopoverBody(body),
        ],
        id=pop_id,
        target=btn_id,
        trigger="legacy",
        placement=placement,
        className="lc-discovery-help-popover",
    )
    return button, popover


def _accordion_title_with_help(spec: dict) -> html.Div:
    """Builds an accordion header: title text and a right-aligned ``?``.

    The visible ``?`` is not a Dash target. Page JS opens the matching modal
    without toggling the accordion.

    Args:
        spec (dict): One row of ``_ACCORDION_HELP_SPECS``.

    Returns:
        dash.html.Div: Header row for ``dbc.AccordionItem.title``.
    """
    label = spec["title"]
    help_index = spec["index"]
    return html.Div(
        [
            html.Span(label, className="gp-accordion-title-text"),
            html.Span(
                "?",
                className=(
                    "lc-discovery-help-btn gp-accordion-help "
                    f"gp-accordion-help--{help_index}"
                ),
                role="button",
                tabIndex=0,
                **{
                    "data-gp-accordion-help": help_index,
                    "aria-label": f"Help: {label}",
                },
            ),
        ],
        className="gp-accordion-title-row",
    )


def _accordion_help_modal(spec: dict) -> dbc.Modal:
    """Builds the help modal for one accordion item from its spec row.

    Args:
        spec (dict): One row of ``_ACCORDION_HELP_SPECS``.

    Returns:
        dbc.Modal: Closed on load.
    """
    index = spec["index"]
    return dbc.Modal(
        [
            dbc.ModalHeader(dbc.ModalTitle(spec["modal_title"])),
            dbc.ModalBody(
                dcc.Markdown(
                    spec["markdown"],
                    dangerously_allow_html=bool(spec["allow_html"]),
                )
            ),
            dbc.ModalFooter(
                dbc.Button(
                    spec["close_label"],
                    id={"type": "gp-accordion-help-close", "index": index},
                    color="secondary",
                    size="sm",
                    className="ms-auto",
                    n_clicks=0,
                )
            ),
        ],
        id={"type": "gp-accordion-help-modal", "index": index},
        size=spec["size"],
        is_open=False,
    )


def _accordion_help_proxies() -> html.Div:
    """Hidden buttons the header ``?`` clicks so Dash can open each modal.

    Returns:
        dash.html.Div: One proxy button per accordion help spec.
    """
    return html.Div(
        [
            html.Button(
                type="button",
                id={"type": "gp-accordion-help-open", "index": spec["index"]},
                className=f"gp-help-proxy--{spec['index']}",
                n_clicks=0,
                tabIndex=-1,
                **{
                    "data-gp-help-proxy": spec["index"],
                    "aria-hidden": "true",
                },
            )
            for spec in _ACCORDION_HELP_SPECS
        ],
        className="gp-accordion-help-proxies",
    )


def _active_items_opening_lc(active_item) -> list:
    """Returns the always-open accordion set with Lightcurve and intervals included.

    Args:
        active_item: Current ``active_item`` from ``main-workflow-accordion``
            (list, single id, or ``None``).

    Returns:
        list: Item ids that should be open, including ``ACCORDION_LC_ITEM_ID``.
    """
    if active_item is None:
        items = []
    elif isinstance(active_item, (list, tuple)):
        items = [item for item in active_item if item]
    else:
        items = [active_item]
    if ACCORDION_LC_ITEM_ID not in items:
        items.append(ACCORDION_LC_ITEM_ID)
    return items


def _gp_upload_status(filename: str, *, tone: str) -> html.Div:
    """File name chip shown next to an upload button (shared upload pattern).

    Args:
        filename (str): File name to display; truncated at the front when long.
            For ``tone='busy'`` the shared busy caption is built instead.
        tone (str): ``ok``, ``info``, ``error``, or ``busy``.

    Returns:
        dash.html.Div: Icon plus truncating file name for ``upload-*-text``.
    """
    return upload_status_chip(filename, tone=tone)


(
    _add_interval_help_btn,
    _add_interval_help_pop,
) = _gp_click_help(
    "add_interval",
    "Add interval",
    "The plot starts in zoom. Switch the toolbar to Box Select, then drag a "
    "time range (unfolded) or a phase window on the extended axis −0.5 to 1.5 "
    "(folded; width ≤ 1). Re-adding the same window is rejected. See TIPS "
    "under the plot for the full workflow.",
)
# Workflow guide under the plot: longer than a per-control ? and opened on demand
(
    _prep_tips_btn,
    _prep_tips_pop,
) = _gp_click_help(
    "prep_tips",
    "Tips: selecting and removing intervals",
    [
        html.P(
            "Unfolded curve: the plot starts in zoom. Switch the toolbar to "
            "Box Select, drag a time range, and press Add interval.",
            className="mb-2",
        ),
        html.P(
            "If the period is known, add every cycle at once: switch on Fold, "
            "switch the toolbar to Box Select, drag on the extended phase axis "
            "(−0.5 to 1.5, box width ≤ 1) and press Add interval. Matching "
            "intervals from all cycles are added automatically, and you can "
            "unfold the curve afterwards.",
            className="mb-2",
        ),
        html.P(
            "To drop intervals, unfold the curve, switch on Mark bands, and click "
            "inside a green vertical strip (anywhere in its time range, not only "
            "the outline). It turns rose; click again to unmark. Then press "
            "Remove marked. Do not use the Plotly pan/zoom tools for this. "
            "Marking is unavailable while the curve is folded.",
            className="mb-2",
        ),
        html.P(
            "Marking is unavailable on a folded curve, because one interval maps to "
            "several phase rectangles. Existing marks are kept and reappear when you "
            "unfold.",
            className="mb-2",
        ),
        html.P(
            "Mark bands and Remove trend both use the pointer on the plot, so only "
            "one of them can be active at a time.",
            className="mb-2",
        ),
        html.P(
            "After trend removal, use Download light curve under Export settings "
            "to save the current stored light curve.",
            className="mb-0",
        ),
    ],
    placement="top",
    label="TIPS",
    trigger_class_name="lc-discovery-help-btn gp-prep-tips-btn",
)
(
    _prep_registry_help_btn,
    _prep_registry_help_pop,
) = _gp_click_help(
    "prep_registry",
    "Show intervals registry",
    "Opens the Selected intervals side list. Building that list (one card per "
    "window) is costly for hundreds of intervals. Interval stripes on the prep "
    "plot are drawn whenever intervals are loaded; this switch only controls "
    "the registry panel.",
)
(
    _prep_errorbars_help_btn,
    _prep_errorbars_help_pop,
) = _gp_click_help(
    "prep_errorbars",
    "Show error bars",
    "Draws uncertainty bars on the prep plot. This increases data sent to the browser "
    "and can slow pan/zoom and selection on long light curves.",
)
(
    _remove_trend_help_btn,
    _remove_trend_help_pop,
) = _gp_click_help(
    "remove_trend",
    "Remove trend",
    "Unfolded prep plot only. Switch on and click once: a horizontal dashed line "
    "appears at that level (four-fifths of the visible width) and the Apply and "
    "Clear buttons appear beside this switch. Drag the handles to adjust, then "
    "Apply trend removal, which also switches this off. Uses the current "
    "Magnitudes/Flux view. Reload the light curve to undo.",
)
(
    _guess_sigma_help_btn,
    _guess_sigma_help_pop,
) = _gp_click_help(
    "guess_sigma",
    "Guess sigma",
    "Auto-estimate noise (ignore provided uncertainties)",
)
(
    _noise_scale_help_btn,
    _noise_scale_help_pop,
) = _gp_click_help(
    "noise_scale",
    "Noise scale",
    "Assumed noise scale: empirical correction (↑ smooth, ↓ wiggly). "
    "Allows not quite fair to tweak uncertainties",
)
(
    _kernel_type_help_btn,
    _kernel_type_help_pop,
) = _gp_click_help(
    "kernel_type",
    "Kernel smoothness type",
    "Matern (nu=2.5): twice differentiable, physically realistic"
    "RBF (Radial Basis Function): infinitely differentiable, extremely smooth)",
)
(
    _length_scale_help_btn,
    _length_scale_help_pop,
) = _gp_click_help(
    "length_scale",
    "Length scale (min / init / max)",
    "GP smoothness (in days, as x-axis). Increase if fit is too wiggly, "
    "decrease if it misses structure.",
)
(
    _amplitude_help_btn,
    _amplitude_help_pop,
) = _gp_click_help(
    "signal_amplitude",
    "Signal amplitude (min / init / max)",
    "GP vertical scale (y-axis). Sets the 'headroom' for peak height. "
    "Since flux is normalised to 1.0, values between 0.1 and 10.0 are usually safe. "
    "Best left alone unless the model is failing to reach the top of your peak!",
)
(
    _mavka_method_help_btn,
    _mavka_method_help_pop,
) = _gp_click_help(
    "mavka_method",
    "Approximation method",
    [
        html.P(
            "AP: asymptotic parabola with a tilted core. TOM is the vertex, "
            "kept only if it lies between the junction times C4 and C5.",
            className="mb-2",
        ),
        html.P(
            "WSAP (default): wall-supported asymptotic parabola. TOM is the "
            "midpoint of C4 and C5.",
            className="mb-2",
        ),
        html.P(
            "WSL: wall-supported flat bottom. TOM is the midpoint of the flat part.",
            className="mb-2",
        ),
        html.P(
            "A: broken linear model; two slopes meet at C4.",
            className="mb-2",
        ),
        html.P(
            "Fits ignore photometric uncertainties; σ(TOM) comes from the "
            "parameter covariance. One method is fitted at a time.",
            className="mb-0",
        ),
    ],
)
(
    _mavka_extrema_help_btn,
    _mavka_extrema_help_pop,
) = _gp_click_help(
    "mavka_extrema",
    "Search extrema",
    "Times a trough in the current Magnitudes/Flux view from accordion 1. "
    "Search maxima is listed to match the GP control; it is not implemented "
    "in this version.",
)
(
    _parabola_extrema_help_btn,
    _parabola_extrema_help_pop,
) = _gp_click_help(
    "parabola_extrema",
    "Search extrema",
    "Times a trough or a peak in the current Magnitudes/Flux view from "
    "accordion 1. The vertex of the local parabola must lie inside the fit "
    "window, and its curvature must match this choice.",
)
(
    _parabola_weights_help_btn,
    _parabola_weights_help_pop,
) = _gp_click_help(
    "parabola_weights",
    "Inverse-variance weights",
    "When on, each in-window point is weighted by 1/σ². If photometric "
    "uncertainties are missing, or any in-window point lacks a finite positive "
    "error, that interval fails instead of fitting unweighted.",
)
_MAX_HALF_WIDTH_HELP = (
    "Optional. If a marked interval is wider than twice this value, that "
    "interval is trimmed to ± this many days around its midpoint. Narrower "
    "intervals are left unchanged. Leave empty to use every point in the "
    "marked interval."
)
(
    _gp_half_width_help_btn,
    _gp_half_width_help_pop,
) = _gp_click_help(
    "gp_max_half_width",
    "Max half-width",
    _MAX_HALF_WIDTH_HELP,
)
(
    _mavka_half_width_help_btn,
    _mavka_half_width_help_pop,
) = _gp_click_help(
    "mavka_max_half_width",
    "Max half-width",
    _MAX_HALF_WIDTH_HELP,
)
(
    _parabola_half_width_help_btn,
    _parabola_half_width_help_pop,
) = _gp_click_help(
    "parabola_max_half_width",
    "Max half-width",
    _MAX_HALF_WIDTH_HELP,
)
(
    _oc_source_help_btn,
    _oc_source_help_pop,
) = _gp_click_help(
    "oc_source",
    "ToM source",
    "Gaussian Process, MAVKA, and Parabola use Keep-marked successes from those "
    "accordions. Upload reads a compact ToM .dat exported from GP, MAVKA, or "
    "Parabola (JD and σ in days). Hash comments from that file are copied into "
    "the O-C export.",
)
(
    _oc_ephemeris_help_btn,
    _oc_ephemeris_help_pop,
) = _gp_click_help(
    "oc_ephemeris",
    "Trial ephemeris",
    "P and Epoch are independent of accordion 1. Take from lightcurve copies "
    "the current folding P and Epoch into these fields and overwrites them.",
)
(
    _oc_shift_help_btn,
    _oc_shift_help_pop,
) = _gp_click_help(
    "oc_cycle_shift",
    "Cycle corrections",
    "For every ToM at or after the given time (same scale as Epoch: "
    f"{page_time_label()}), add integer ΔE to the rounded cycle. Several "
    "rows accumulate. Use +1 or −1 to fix a cycle slip.",
)
(
    _oc_period_correct_help_btn,
    _oc_period_correct_help_pop,
) = _gp_click_help(
    "oc_period_correct",
    "Period correction",
    "Zoom the diagram and press Use visible range to choose which points "
    "enter the fit; the whole O-C stays visible. Restore full O-C uses every "
    "point. Correct period fits a straight line to O-C versus time in that "
    "window (cycle numbers stay fixed after cycle corrections) and overlays "
    "it. It proposes a new P and Epoch but does not change the trial fields "
    "or replot. Adopt ephemeris writes those values into P and Epoch; press "
    "Plot yourself to rebuild the O-C.",
)


GP_CHECKLIST_SWITCH_ON = 1


def _max_half_width_block(input_id: str, help_btn) -> html.Div:
    """Builds the shared Max half-width sidebar control.

    Args:
        input_id (str): Dash id for the numeric input.
        help_btn: Page ``?`` button for this field.

    Returns:
        dash.html.Div: Heading row and input group.
    """
    return html.Div(
        [
            html.Div(
                [
                    html.Label("Max half-width", className="gp-section-label mb-0"),
                    html.Div(help_btn, className="lc-discovery-field-help"),
                ],
                className="gp-sidebar-heading-row",
            ),
            dbc.InputGroup(
                [
                    dbc.Input(
                        id=input_id,
                        type="number",
                        placeholder="no limit",
                    ),
                    dbc.InputGroupText("d"),
                ],
                size="sm",
                className="gp-sidebar-group",
            ),
        ]
    )


def _timing_review_toolbar(
    *,
    filename_id: str,
    filename_placeholder: str,
    download_btn_id: str,
    select_all_id: str,
    unselect_all_id: str,
    prev_id: str,
    page_label_id: str,
    next_id: str,
) -> html.Div:
    """Download row above the review pager, shared by GP, MAVKA, and Parabola.

    Args:
        filename_id (str): Export filename input id.
        filename_placeholder (str): Filename placeholder.
        download_btn_id (str): Download button id.
        select_all_id (str): Select-all button id.
        unselect_all_id (str): Unselect-all button id.
        prev_id (str): Previous-page button id.
        page_label_id (str): Page caption id.
        next_id (str): Next-page button id.

    Returns:
        dash.html.Div: Toolbar with download first, then Review controls.
    """
    return html.Div(
        [
            dbc.Row(
                [
                    dbc.Col(
                        dbc.InputGroup(
                            [
                                dbc.Input(
                                    id=filename_id,
                                    placeholder=filename_placeholder,
                                    type="text",
                                    size="sm",
                                ),
                                dbc.Button(
                                    "Download",
                                    id=download_btn_id,
                                    color="primary",
                                    size="sm",
                                ),
                            ],
                            className="gp-export-group",
                        ),
                        width="auto",
                    ),
                ],
                className="align-items-center g-2 justify-content-end",
            ),
            dbc.Row(
                [
                    dbc.Col(
                        html.H6("Review", className="gp-card-title"),
                        width="auto",
                    ),
                    dbc.Col(
                        dbc.Button(
                            "Select all",
                            id=select_all_id,
                            size="sm",
                            color="secondary",
                            outline=True,
                        ),
                        width="auto",
                    ),
                    dbc.Col(
                        dbc.Button(
                            "Unselect all",
                            id=unselect_all_id,
                            size="sm",
                            color="secondary",
                            outline=True,
                        ),
                        width="auto",
                    ),
                    dbc.Col(
                        [
                            dbc.Button(
                                "Previous page",
                                id=prev_id,
                                size="sm",
                                outline=True,
                                color="secondary",
                            ),
                            html.Span(
                                id=page_label_id,
                                className="gp-review-page-caption",
                            ),
                            dbc.Button(
                                "Next page",
                                id=next_id,
                                size="sm",
                                outline=True,
                                color="secondary",
                            ),
                        ],
                        width="auto",
                        className="gp-review-pager",
                    ),
                ],
                className="align-items-center g-2",
            ),
        ],
        className="gp-review-toolbar",
    )


def gp_mark_mode_checklist_options(*, disabled: bool = False) -> list[dict]:
    """Builds ``dbc.Checklist`` options for the prep-plot Mark bands switch.

    Args:
        disabled (bool): When ``True``, the switch cannot be turned on (folded LC).

    Returns:
        list[dict]: Single-option checklist payload for ``gp-interval-mark-mode``.
    """
    return [
        {
            "label": "Mark bands",
            "value": GP_CHECKLIST_SWITCH_ON,
            "disabled": disabled,
        }
    ]


def gp_trend_mode_checklist_options(*, disabled: bool = False) -> list[dict]:
    """Builds ``dbc.Checklist`` options for the prep-plot Remove trend switch.

    Args:
        disabled (bool): When ``True``, the switch cannot be turned on (folded LC).

    Returns:
        list[dict]: Single-option checklist payload for ``gp-prep-trend-mode``.
    """
    return [
        {
            "label": "Remove trend",
            "value": GP_CHECKLIST_SWITCH_ON,
            "disabled": disabled,
        }
    ]


def gp_checklist_switch_is_on(value) -> bool:
    """Returns whether a sidebar checklist switch (Fold, Remove trend, etc.) is on.

    Args:
        value: ``dbc.Checklist`` value (list of selected option values).

    Returns:
        bool: ``True`` when switch option ``1`` is selected.
    """
    return isinstance(value, list) and GP_CHECKLIST_SWITCH_ON in value


def gp_parse_oc_coefficient(value) -> float:
    """Parses one quadratic O-C coefficient from a sidebar number input.

    Args:
        value: Raw ``dbc.Input`` value (number or empty).

    Returns:
        float: Parsed coefficient, or ``0.0`` when empty.
    """
    if value is None or value == "":
        return 0.0
    return float(value)


def LegendItem(color, label, mode="line"):
    """Builds one legend row: a colour swatch plus its caption.

    Args:
        color (str): Any CSS colour taken from the corresponding plot trace.
        label (str): Caption shown next to the swatch.
        mode (str): Swatch shape, ``line``, ``dashed`` or ``circle``.

    Returns:
        dash.html.Div: Legend row component.

    Raises:
        ValueError: If ``mode`` is not a supported swatch shape.
    """
    if mode not in ("line", "dashed", "circle"):
        raise ValueError(f"Unsupported legend swatch mode: {mode}")

    # Geometry lives in gp_for_oc.css; only the trace colour is data-driven.
    swatch_style = (
        {"borderTopColor": color} if mode == "dashed" else {"backgroundColor": color}
    )
    return html.Div(
        [
            html.Span(
                className=f"gp-legend-swatch gp-legend-swatch-{mode}",
                style=swatch_style,
            ),
            html.Span(label),
        ],
        className="gp-legend-item",
    )


# ==================== Lightcurve GUI ==================

GP_PHOTCAL_ID_PREFIX = "gp-photcal"
_GP_PHOTCAL_IDS = photcal_field_ids(GP_PHOTCAL_ID_PREFIX)
_GP_PHOTCAL_FIELDS = (
    "filter_name",
    "zp_flux",
    "zp_flux_unit",
    "zp_mag",
    "mag_sys",
    "flux_unit",
)


def _gp_columns_section() -> html.Div:
    """Builds the Columns collapse: photometry, time and label column of the upload.

    Same structure as the Calibration collapse; the controls are the shared
    ``column_choice_controls``.

    Returns:
        dash.html.Div: Heading row plus ``dbc.Collapse`` body.
    """
    help_btn, help_pop = _gp_click_help(
        "columns",
        "Columns",
        "Which columns of the uploaded file make the light curve. The defaults "
        "are the first magnitude column (else flux), the time column the file "
        "links to it, and the first label column. The error column is the one "
        "the file pairs with the photometry. If the file does not say which one "
        "it is, the curve has no errors; a button lets you accept the column "
        "suggested from the names. Changing a column reads the file "
        "again, like a fresh upload: intervals, trends and fits are reset.",
    )
    return html.Div(
        [
            html.Div(
                [
                    dbc.Button(
                        html.I(id="gp-columns-icon", className="bi bi-chevron-right"),
                        id="gp-columns-toggle",
                        color="link",
                        size="sm",
                        className="lcp-drawer-collapse-btn",
                    ),
                    html.Label("Columns", className="lcp-drawer-collapse-title mb-0"),
                    html.Div(help_btn, className="lcp-field-help"),
                ],
                className="lcp-sidebar-heading-row",
            ),
            help_pop,
            dbc.Collapse(
                html.Div(
                    column_choice_controls(_GP_COLUMN_PREFIX),
                    className="lcp-drawer-collapse-body",
                ),
                id="gp-columns-collapse",
                is_open=False,
            ),
        ],
        className="lcp-sidebar-block lcp-drawer-collapse-section",
    )


def _gp_photcal_section() -> html.Div:
    """Builds the Calibration collapse, a copy of the Processor drawer section.

    Same structure and CSS classes as ``_collapsible_drawer_section`` on the
    Light curve Processor page: chevron toggle, bold title, ``?`` help, and a
    closed-by-default collapse holding the shared calibration editor.

    Returns:
        dash.html.Div: Heading row plus ``dbc.Collapse`` body.
    """
    help_btn, help_pop = _gp_click_help(
        "photcal",
        "Calibration",
        "Filter label and zero points used for magnitude↔flux conversion. "
        "Filled from the uploaded lightcurve when present; missing fields "
        "show suggested values. Fill missing defaults only completes empty "
        "zero-point fields (never the filter or values from the file). "
        "Apply calibration writes them into the loaded lightcurve and "
        "recomputes the views.",
    )
    return html.Div(
        [
            html.Div(
                [
                    dbc.Button(
                        html.I(id="gp-photcal-icon", className="bi bi-chevron-right"),
                        id="gp-photcal-toggle",
                        color="link",
                        size="sm",
                        className="lcp-drawer-collapse-btn",
                    ),
                    html.Label(
                        "Calibration", className="lcp-drawer-collapse-title mb-0"
                    ),
                    html.Div(help_btn, className="lcp-field-help"),
                ],
                className="lcp-sidebar-heading-row",
            ),
            help_pop,
            dbc.Collapse(
                html.Div(
                    photcal_editor_body(GP_PHOTCAL_ID_PREFIX),
                    className="lcp-drawer-collapse-body",
                ),
                id="gp-photcal-collapse",
                is_open=False,
            ),
        ],
        className="lcp-sidebar-block lcp-drawer-collapse-section",
    )


sidebar_lc = html.Div(
    [
        # 1. PHASE FOLDING CONTROLS
        html.Div(
            [
                html.Label("Phase folding", className="gp-section-label"),
                dbc.Checklist(
                    options=[{"label": "Fold", "value": GP_CHECKLIST_SWITCH_ON}],  # type: ignore
                    value=[],
                    id="folding-switch",
                    switch=True,
                ),
                dbc.InputGroup(
                    [
                        dbc.InputGroupText("P"),
                        dbc.Input(
                            id="input-period",
                            type="number",
                            placeholder="Period (days)",
                        ),
                    ],
                    size="sm",
                ),
                dbc.InputGroup(
                    [
                        dbc.InputGroupText(page_epoch_addon_label()),
                        dbc.Input(
                            id="input-epoch",
                            type="number",
                            placeholder=page_time_label(),
                        ),
                    ],
                    size="sm",
                ),
                dbc.RadioItems(
                    id="gp-fold-ephemeris-mode",
                    options=[
                        {"label": " Constant period", "value": FOLD_EPHEMERIS_CONSTANT},
                        {
                            "label": " Quadratic O-C",
                            "value": FOLD_EPHEMERIS_QUADRATIC_OC,
                        },
                    ],
                    value=FOLD_EPHEMERIS_CONSTANT,
                    inputStyle={"marginRight": "6px"},
                    labelStyle={"display": "block", "marginBottom": "0.25rem"},
                ),
                html.Div(
                    [
                        dbc.InputGroup(
                            [
                                dbc.InputGroupText("a"),
                                dbc.Input(
                                    id="input-oc-a",
                                    type="number",
                                    placeholder="0",
                                    value=0,
                                ),
                            ],
                            size="sm",
                        ),
                        dbc.InputGroup(
                            [
                                dbc.InputGroupText("b"),
                                dbc.Input(
                                    id="input-oc-b",
                                    type="number",
                                    placeholder="0",
                                    value=0,
                                ),
                            ],
                            size="sm",
                        ),
                        dbc.InputGroup(
                            [
                                dbc.InputGroupText("c"),
                                dbc.Input(
                                    id="input-oc-c",
                                    type="number",
                                    placeholder="0",
                                    value=0,
                                ),
                            ],
                            size="sm",
                        ),
                        html.Div(
                            "O-C (days) = aE² + bE + c",
                            className="small text-muted",
                        ),
                    ],
                    id="gp-quadratic-oc-fields",
                    className="gp-sidebar-btn-stack d-none",
                ),
                html.Div(id="gp-fold-feedback", className="gp-export-feedback"),
            ],
            className="gp-sidebar-block",
        ),
        html.Hr(),
        # 2. VIEW SETTINGS
        html.Div(
            [
                html.Label("View settings", className="gp-section-label"),
                dbc.RadioItems(
                    id="gp_time_axis_switch",
                    options=[
                        {"label": f" {page_time_label()}", "value": TIME_AXIS_MJD},
                        {"label": " Date", "value": TIME_AXIS_DATE},
                    ],
                    value=TIME_AXIS_MJD,
                    persistence=True,
                    inputStyle={"marginRight": "6px"},
                    labelStyle={"marginRight": "12px"},
                ),
                dbc.RadioItems(
                    options=[  # type: ignore
                        {"label": "Magnitudes", "value": "mag"},
                        {"label": "Flux", "value": "flux"},
                    ],
                    value="mag",
                    id="view-mode-radio",
                ),
                html.Div(
                    [
                        dbc.Switch(
                            id="gp-prep-show-registry",
                            label="Show intervals registry",
                            value=False,
                        ),
                        html.Div(
                            _prep_registry_help_btn, className="lc-discovery-field-help"
                        ),
                    ],
                    className="gp-sidebar-switch-row",
                ),
                html.Div(
                    [
                        dbc.Switch(
                            id="gp-prep-show-errorbars",
                            label="Show error bars",
                            value=False,
                        ),
                        html.Div(
                            _prep_errorbars_help_btn,
                            className="lc-discovery-field-help",
                        ),
                    ],
                    className="gp-sidebar-switch-row",
                ),
                html.Label("Working range", className="gp-export-sublabel"),
                html.Div(
                    id="gp-prep-working-window-status",
                    className="small text-muted",
                ),
                html.Div(
                    [
                        dbc.Button(
                            "Use visible range",
                            id="btn-use-visible-range",
                            color="primary",
                            size="sm",
                        ),
                        dbc.Button(
                            "Restore full light curve",
                            id="btn-restore-full-lc",
                            color="secondary",
                            outline=True,
                            size="sm",
                            disabled=True,
                        ),
                    ],
                    className="gp-sidebar-btn-stack",
                ),
                html.Div(
                    id="gp-prep-working-window-feedback", className="gp-export-feedback"
                ),
            ],
            className="gp-sidebar-block",
        ),
        _prep_registry_help_pop,
        _prep_errorbars_help_pop,
        _gp_columns_section(),
        _gp_photcal_section(),
        html.Hr(),
        # 3. --- EXPORT ---
        html.Div(
            [
                html.Label("Export settings", className="gp-section-label"),
                html.Div(
                    [
                        html.Label("Intervals", className="gp-export-sublabel"),
                        dbc.InputGroup(
                            [
                                dbc.Input(
                                    id="export-intervals-filename",
                                    placeholder="intervals_int",
                                    type="text",
                                    value="",
                                ),
                                dbc.Button(
                                    "Download",
                                    id="btn-download-intervals",
                                    color="primary",
                                ),
                            ],
                            size="sm",
                        ),
                    ],
                    className="gp-export-block",
                ),
                html.Div(
                    [
                        html.Label("Light curve", className="gp-export-sublabel"),
                        dbc.Select(
                            options=EXPORT_FORMAT_OPTIONS,  # type: ignore[arg-type]
                            value=DEFAULT_EXPORT_FORMAT,
                            id="gp-lc-export-format",
                            size="sm",
                        ),
                        dbc.InputGroup(
                            [
                                dbc.Input(
                                    id="export-lc-filename",
                                    placeholder="lightcurve_export",
                                    type="text",
                                    value="gp_lightcurve",
                                ),
                                dbc.Button(
                                    "Download",
                                    id="btn-download-lc",
                                    color="primary",
                                    disabled=True,
                                ),
                            ],
                            size="sm",
                            className="gp-lc-export-actions",
                        ),
                        html.Div(
                            id="gp-lc-export-feedback", className="gp-export-feedback"
                        ),
                    ],
                    className="gp-export-block",
                ),
                dcc.Download(id="download-intervals-file"),
                dcc.Download(id="download-lc-file"),
            ],
            className="gp-sidebar-block gp-export-stack",
        ),
    ],
    className="gp-sidebar bg-light border rounded shadow-sm",
)

# Actions that operate on the plot (and the interval set built from it) live
# above the graph: Add interval, registry clear actions, marking, and trend.
prep_plot_toolbar = html.Div(
    [
        html.Div(
            [
                dbc.Button(
                    "Add interval",
                    id="btn-add-interval",
                    color="primary",
                    size="sm",
                ),
                html.Div(_add_interval_help_btn, className="lc-discovery-field-help"),
                dbc.Button(
                    "Clear empty",
                    id="btn-remove-empty-intervals",
                    color="link",
                    size="sm",
                    disabled=True,
                    className="gp-registry-action gp-registry-action-caution",
                ),
                dbc.Button(
                    "Clear all",
                    id="btn-clear-intervals",
                    color="link",
                    size="sm",
                    disabled=True,
                    className="gp-registry-action text-danger",
                ),
            ],
            className="gp-plot-toolbar-cluster",
        ),
        html.Div(
            [
                dbc.Checklist(
                    options=gp_mark_mode_checklist_options(disabled=False),  # type: ignore
                    value=[],
                    id="gp-interval-mark-mode",
                    switch=True,
                ),
                dbc.Button(
                    "Remove marked",
                    id="btn-remove-marked-intervals",
                    color="primary",
                    size="sm",
                    disabled=True,
                ),
                dbc.Button(
                    "Clear marks",
                    id="btn-clear-interval-marks",
                    color="secondary",
                    outline=True,
                    size="sm",
                    disabled=True,
                ),
            ],
            className="gp-plot-toolbar-cluster",
        ),
        html.Div(
            [
                dbc.Checklist(
                    options=gp_trend_mode_checklist_options(disabled=False),  # type: ignore
                    value=[],
                    id="gp-prep-trend-mode",
                    switch=True,
                ),
                html.Div(_remove_trend_help_btn, className="lc-discovery-field-help"),
                html.Div(
                    [
                        dbc.Button(
                            "Apply",
                            id="btn-apply-prep-trend",
                            color="primary",
                            size="sm",
                        ),
                        dbc.Button(
                            "Clear trend line",
                            id="btn-clear-prep-trend",
                            color="secondary",
                            outline=True,
                            size="sm",
                        ),
                    ],
                    id="gp-trend-actions",
                    className="gp-plot-toolbar-actions d-none",
                ),
            ],
            className="gp-plot-toolbar-cluster",
        ),
        html.Div(
            [
                html.Div(id="gp-interval-add-feedback"),
                html.Div(id="gp-trend-feedback"),
            ],
            className="gp-plot-toolbar-feedback",
        ),
        _add_interval_help_pop,
        _remove_trend_help_pop,
    ],
    className="gp-plot-toolbar",
)

graph_lc = html.Div(
    [
        prep_plot_toolbar,
        html.Div(
            dcc.Graph(
                id="prep-graph",
                config={  # type: ignore
                    "scrollZoom": True,
                    "displaylogo": False,
                    "doubleClick": False,
                    # Interval bands stay non-editable; trend line editing is toggled in JS
                    "edits": {"shapePosition": False},
                    # Lasso is unused: intervals come from Box Select, and the
                    # trend line is placed by clicking.
                    "modeBarButtonsToRemove": ["lasso2d"],
                },
                className="gp-prep-graph",
            ),
            id="prep-graph-shell",
        ),
        html.Div([_prep_tips_btn, _prep_tips_pop], className="mt-2"),
    ],
    className="border rounded p-2 bg-white",
)

intervals_registry = html.Div(
    [
        html.Div(
            [
                html.H6("Selected intervals", className="gp-card-title"),
            ],
            className="gp-registry-header",
        ),
        html.Div(
            id="registry-list-container",
            children=[
                # We'll use a Dash Table or a List of Cards here
                html.P("No intervals selected.", className="text-muted small")
            ],
        ),
    ],
    className="gp-registry-panel border rounded bg-light",
)

registry_toggle_btn = dbc.Button(
    # region unfold
    html.I(className="bi bi-chevron-left", id="registry-toggle-icon"),
    id="btn-toggle-registry",
    color="light",
    size="sm",
    className="gp-registry-toggle border shadow-sm p-1",
    # endregion
)
# ===================  GP GUI ===========================


sidebar_gp = html.Div(
    [
        # 1. COLLAPSIBLE LEGEND
        dbc.Button(
            "Show legend",
            id="toggle-legend-btn",
            color="link",
            size="sm",
            className="p-0 text-decoration-none",
        ),
        dbc.Collapse(
            html.Div(
                [
                    LegendItem("black", "Data points", mode="circle"),
                    LegendItem("rgb(31, 119, 180)", "GP mean", mode="line"),
                    LegendItem(
                        "rgba(31, 119, 180, 0.25)", "GP ±1σ confidence", mode="line"
                    ),
                    LegendItem("magenta", "Peak estimate", mode="dashed"),
                    LegendItem("orange", "Posterior draws", mode="circle"),
                    LegendItem("green", "Guess", mode="dashed"),
                ],
                className="p-2 border rounded bg-white",
            ),
            id="legend-collapse",
            is_open=False,
            className="gp-sidebar-group",
        ),
        # 2. PRIMARY ACTION BUTTONS
        dbc.Row(
            [
                dbc.Col(
                    dbc.Button(
                        "Run GP",
                        id="run-btn",
                        color="primary",
                        className="w-100",
                        size="sm",
                    ),
                    width=7,
                ),
                dbc.Col(
                    dbc.Button(
                        "Stop",
                        id="stop-btn",
                        color="danger",
                        outline=True,
                        className="w-100",
                        size="sm",
                    ),
                    width=5,
                ),
            ],
            className="g-2 gp-sidebar-group",
        ),
        # 3. GLOBAL MODEL SETTINGS
        dbc.Row(
            [
                dbc.Col(
                    [
                        dbc.Select(
                            id="extrema-mode",
                            options=[  # type: ignore
                                {"label": "Search minima", "value": "min"},
                                {"label": "Search maxima", "value": "max"},
                            ],
                            value=EXTREMA_MODE,
                            size="sm",
                        )
                    ],
                    width=12,
                ),
            ],
            className="g-2 gp-sidebar-group",
        ),
        _max_half_width_block("gp-max-half-width", _gp_half_width_help_btn),
        # Two noise settings share one row; labels sit above so the columns line up
        dbc.Row(
            [
                dbc.Col(
                    [
                        html.Div(
                            [
                                html.Label(
                                    "Guess sigma", className="gp-section-label mb-0"
                                ),
                                html.Div(
                                    _guess_sigma_help_btn,
                                    className="lc-discovery-field-help",
                                ),
                            ],
                            className="gp-sidebar-heading-row",
                        ),
                        html.Div(
                            dbc.Switch(id="guess-sigma", value=GUESS_SIGMA),
                            className="gp-field-switch",
                        ),
                    ],
                    width=6,
                ),
                dbc.Col(
                    [
                        html.Div(
                            [
                                html.Label(
                                    "Noise scale", className="gp-section-label mb-0"
                                ),
                                html.Div(
                                    _noise_scale_help_btn,
                                    className="lc-discovery-field-help",
                                ),
                            ],
                            className="gp-sidebar-heading-row",
                        ),
                        dbc.Input(
                            id={"type": "float-input", "index": "noise_scale"},
                            type="number",
                            size="sm",
                            step="any",
                            value=params_float["noise_scale"],
                        ),
                    ],
                    width=6,
                ),
            ],
            className="g-2 gp-sidebar-group",
        ),
        html.Hr(),
        # 4. KERNEL PARAMETERS (Compact Triples)
        # Kernel Selection
        html.Div(
            [
                html.Label("Kernel smoothness type", className="gp-section-label mb-0"),
                html.Div(_kernel_type_help_btn, className="lc-discovery-field-help"),
            ],
            className="gp-sidebar-heading-row",
        ),
        dbc.RadioItems(
            id="kernel-type",
            options=[  # type: ignore
                {"label": "Matern 2.5", "value": "matern"},
                {"label": "RBF", "value": "rbf"},
            ],
            value=KERNEL_TYPE,
            inline=True,
            className="gp-sidebar-group",
        ),
        # html.Label("White Kernel (Min / Val /  Max)", className="small fw-bold", id='wk-label'),
        # dbc.Tooltip("Extra noise allowance", target='wk-label'),
        # dbc.Row([
        #     dbc.Col(dbc.Input(
        #         id={'type': 'float-input', 'index': "white_noise_level_min"},
        #         size="sm",
        #         type="number", step=0.001,
        #         value=params_float["white_noise_level_min"]), width=4),
        #     dbc.Col(dbc.Input(
        #         id={'type': 'float-input', 'index': "white_noise_level_init"},
        #         size="sm",
        #         type="number", step=0.001,
        #         value=params_float["white_noise_level_init"]), width=4),
        #     dbc.Col(dbc.Input(
        #         id={'type': 'float-input', 'index': "white_noise_level_max"},
        #         size="sm",
        #         type="number", step=0.001,
        #         value=params_float["white_noise_level_max"]), width=4),
        # ]),
        # Length Scale Inputs
        html.Div(
            [
                html.Label(
                    "Length scale (min / init / max)", className="gp-section-label mb-0"
                ),
                html.Div(_length_scale_help_btn, className="lc-discovery-field-help"),
            ],
            className="gp-sidebar-heading-row",
        ),
        dbc.Row(
            [
                dbc.Col(
                    dbc.Input(
                        id={"type": "float-input", "index": "length_scale_min"},
                        size="sm",
                        type="number",
                        step="any",
                        className="gp-limit-min",
                        value=params_float["length_scale_min"],
                    ),
                    width=4,
                ),
                dbc.Col(
                    dbc.Input(
                        size="sm",
                        id={"type": "float-input", "index": "length_scale_init"},
                        type="number",
                        # step=0.001,
                        step="any",
                        value=params_float["length_scale_init"],
                    ),
                    width=4,
                ),
                dbc.Col(
                    dbc.Input(
                        size="sm",
                        id={"type": "float-input", "index": "length_scale_max"},
                        type="number",
                        step="any",
                        className="gp-limit-max",
                        value=params_float["length_scale_max"],
                    ),
                    width=4,
                ),
            ],
            className="g-1 gp-sidebar-group",
        ),
        html.Div(
            [
                html.Label(
                    "Signal amplitude (min / init / max)",
                    className="gp-section-label mb-0",
                ),
                html.Div(_amplitude_help_btn, className="lc-discovery-field-help"),
            ],
            className="gp-sidebar-heading-row",
        ),
        dbc.Row(
            [
                dbc.Col(
                    dbc.Input(
                        id={"type": "float-input", "index": "amplitude_min"},
                        size="sm",
                        type="number",
                        step="any",
                        className="gp-limit-min",
                        value=params_float["amplitude_min"],
                    ),
                    width=4,
                ),
                dbc.Col(
                    dbc.Input(
                        size="sm",
                        id={"type": "float-input", "index": "amplitude_init"},
                        type="number",
                        # step=0.001,
                        step="any",
                        value=params_float["amplitude_init"],
                    ),
                    width=4,
                ),
                dbc.Col(
                    dbc.Input(
                        size="sm",
                        id={"type": "float-input", "index": "amplitude_max"},
                        type="number",
                        step="any",
                        className="gp-limit-max",
                        value=params_float["amplitude_max"],
                    ),
                    width=4,
                ),
            ],
            className="g-1 gp-sidebar-group",
        ),
        dbc.Button(
            "Guess parameters",
            id="reset-btn",
            color="primary",
            size="sm",
            className="w-100",
        ),
        _guess_sigma_help_pop,
        _noise_scale_help_pop,
        _kernel_type_help_pop,
        _length_scale_help_pop,
        _amplitude_help_pop,
        _gp_half_width_help_pop,
    ],
    className="gp-sidebar bg-light border rounded shadow-sm",
)


def _live_processing_layout():
    """Fixed-slot grid for GP Processing View (see ``extrema_modeller_appearance``)."""
    return dbc.Row(
        [
            dbc.Col(
                html.Div(
                    id={"type": "gp-live-slot", "index": slot_idx},
                    children=live_slot_waiting(),
                ),
                width=CARD_COL_WIDTH,
                className="px-1 mb-2",
            )
            for slot_idx in range(PAGE_SIZE)
        ],
        id="live-graphs-container",
        className="g-2",
    )


# =====================  LAYOUT ==================================================
graph_gp = html.Div(
    [
        html.Div(id="finished-signal", style={"display": "none"}),
        # signal for gp status, Allowed: "WAITING" and "FINISHED"
        # 1. DYNAMIC HEADER: title row + live progress (progress does not sit in the grid)
        html.Div(
            id="gp-header-area",
            children=[
                html.Div(
                    [
                        html.H6("GP processing view", className="gp-card-title"),
                        dbc.Badge(
                            "Waiting for run",
                            color="secondary",
                            id="gp-view-badge",
                            className="ms-2",
                        ),
                    ],
                    className="d-flex align-items-center",
                ),
            ],
            className="mb-1",
        ),
        html.Div(id="gp-live-progress-label", className="small text-muted mb-3"),
        # 1. LIVE VIEW: fixed grid, updated per finished extremum
        _live_processing_layout(),
        # 3. FINAL REVIEW
        html.Div(
            id="final-review-container",
            style={"display": "none"},
            children=[
                html.Hr(className="my-4"),
                dbc.Card(
                    [
                        dbc.CardBody(
                            _timing_review_toolbar(
                                filename_id="export-filename",
                                filename_placeholder="results_gp",
                                download_btn_id="save-file-btn",
                                select_all_id="select-all-btn",
                                unselect_all_id="unselect-all-btn",
                                prev_id="gp-review-prev",
                                page_label_id="gp-review-page-label",
                                next_id="gp-review-next",
                            ),
                            className="gp-review-toolbar-body",
                        )
                    ],
                    className="bg-light mb-3",
                ),
                dbc.Row(id="graphs-container", className="g-2"),
            ],
        ),
        dcc.Download(id="download-results"),
        dcc.Store(id="store-results-data"),
    ],
    className="p-2",
)


sidebar_mavka = html.Div(
    [
        dbc.Button(
            "Show legend",
            id="toggle-mavka-legend-btn",
            color="link",
            size="sm",
            className="p-0 text-decoration-none",
        ),
        dbc.Collapse(
            html.Div(
                [
                    LegendItem("black", "Data points", mode="circle"),
                    LegendItem(MAVKA_PIECE_COLOURS["left"], "Left wing", mode="line"),
                    LegendItem(MAVKA_PIECE_COLOURS["core"], "Core", mode="line"),
                    LegendItem(MAVKA_PIECE_COLOURS["right"], "Right wing", mode="line"),
                    LegendItem("magenta", "TOM estimate", mode="dashed"),
                    LegendItem("maroon", "C4 / C5 junctions", mode="dashed"),
                ],
                className="p-2 border rounded bg-white",
            ),
            id="mavka-legend-collapse",
            is_open=False,
            className="gp-sidebar-group",
        ),
        dbc.Row(
            [
                dbc.Col(
                    dbc.Button(
                        "Run MAVKA",
                        id="mavka-run-btn",
                        color="primary",
                        className="w-100",
                        size="sm",
                    ),
                    width=7,
                ),
                dbc.Col(
                    dbc.Button(
                        "Stop",
                        id="mavka-stop-btn",
                        color="danger",
                        outline=True,
                        className="w-100",
                        size="sm",
                    ),
                    width=5,
                ),
            ],
            className="g-2 gp-sidebar-group",
        ),
        html.Div(
            [
                html.Label("Search extrema", className="gp-section-label mb-0"),
                html.Div(_mavka_extrema_help_btn, className="lc-discovery-field-help"),
            ],
            className="gp-sidebar-heading-row",
        ),
        dbc.Select(
            id="mavka-extrema-mode",
            options=[  # type: ignore
                {"label": "Search minima", "value": "min"},
                {"label": "Search maxima", "value": "max"},
            ],
            value=DEFAULT_EXTREMA_MODE,
            size="sm",
            className="gp-sidebar-group",
        ),
        html.Div(
            [
                html.Label("Approximation method", className="gp-section-label mb-0"),
                html.Div(_mavka_method_help_btn, className="lc-discovery-field-help"),
            ],
            className="gp-sidebar-heading-row",
        ),
        dbc.Select(
            id="mavka-method",
            options=list(METHOD_OPTIONS),  # type: ignore
            value=DEFAULT_METHOD,
            size="sm",
            className="gp-sidebar-group",
        ),
        _mavka_method_help_pop,
        _mavka_extrema_help_pop,
        _max_half_width_block("mavka-max-half-width", _mavka_half_width_help_btn),
        _mavka_half_width_help_pop,
    ],
    className="gp-sidebar bg-light border rounded shadow-sm",
)


def _mavka_live_processing_layout():
    """Fixed-slot grid for MAVKA processing view."""
    return dbc.Row(
        [
            dbc.Col(
                html.Div(
                    id={"type": "mavka-live-slot", "index": slot_idx},
                    children=mavka_live_slot_waiting(),
                ),
                width=CARD_COL_WIDTH,
                className="px-1 mb-2",
            )
            for slot_idx in range(PAGE_SIZE)
        ],
        id="mavka-live-graphs-container",
        className="g-2",
    )


graph_mavka = html.Div(
    [
        html.Div(id="mavka-finished-signal", style={"display": "none"}),
        html.Div(
            id="mavka-header-area",
            children=[
                html.Div(
                    [
                        html.H6("MAVKA processing view", className="gp-card-title"),
                        dbc.Badge(
                            "Waiting for run",
                            color="secondary",
                            id="mavka-view-badge",
                            className="ms-2",
                        ),
                    ],
                    className="d-flex align-items-center",
                ),
            ],
            className="mb-1",
        ),
        html.Div(id="mavka-live-progress-label", className="small text-muted mb-3"),
        _mavka_live_processing_layout(),
        html.Div(
            id="mavka-final-review-container",
            style={"display": "none"},
            children=[
                html.Hr(className="my-4"),
                dbc.Card(
                    [
                        dbc.CardBody(
                            _timing_review_toolbar(
                                filename_id="mavka-export-filename",
                                filename_placeholder="results_WSAP",
                                download_btn_id="mavka-save-file-btn",
                                select_all_id="mavka-select-all-btn",
                                unselect_all_id="mavka-unselect-all-btn",
                                prev_id="mavka-review-prev",
                                page_label_id="mavka-review-page-label",
                                next_id="mavka-review-next",
                            ),
                            className="gp-review-toolbar-body",
                        )
                    ],
                    className="bg-light mb-3",
                ),
                dbc.Row(id="mavka-graphs-container", className="g-2"),
            ],
        ),
        dcc.Download(id="mavka-download-results"),
        dcc.Store(id="store-mavka-results-data"),
    ],
    className="p-2",
)


sidebar_parabola = html.Div(
    [
        dbc.Button(
            "Show legend",
            id="toggle-parabola-legend-btn",
            color="link",
            size="sm",
            className="p-0 text-decoration-none",
        ),
        dbc.Collapse(
            html.Div(
                [
                    LegendItem("black", "Data points", mode="circle"),
                    LegendItem(PARABOLA_LINE_COLOUR, "Parabola", mode="line"),
                    LegendItem("magenta", "ToM estimate", mode="dashed"),
                ],
                className="p-2 border rounded bg-white",
            ),
            id="parabola-legend-collapse",
            is_open=False,
            className="gp-sidebar-group",
        ),
        dbc.Row(
            [
                dbc.Col(
                    dbc.Button(
                        "Run parabola",
                        id="parabola-run-btn",
                        color="primary",
                        className="w-100",
                        size="sm",
                    ),
                    width=7,
                ),
                dbc.Col(
                    dbc.Button(
                        "Stop",
                        id="parabola-stop-btn",
                        color="danger",
                        outline=True,
                        className="w-100",
                        size="sm",
                    ),
                    width=5,
                ),
            ],
            className="g-2 gp-sidebar-group",
        ),
        html.Div(
            [
                html.Label("Search extrema", className="gp-section-label mb-0"),
                html.Div(
                    _parabola_extrema_help_btn, className="lc-discovery-field-help"
                ),
            ],
            className="gp-sidebar-heading-row",
        ),
        dbc.Select(
            id="parabola-extrema-mode",
            options=[  # type: ignore
                {"label": "Search minima", "value": "min"},
                {"label": "Search maxima", "value": "max"},
            ],
            value=PARABOLA_DEFAULT_EXTREMA_MODE,
            size="sm",
            className="gp-sidebar-group",
        ),
        html.Div(
            [
                html.Label(
                    "Inverse-variance weights", className="gp-section-label mb-0"
                ),
                html.Div(
                    _parabola_weights_help_btn, className="lc-discovery-field-help"
                ),
            ],
            className="gp-sidebar-heading-row",
        ),
        dbc.Switch(
            id="parabola-use-weights",
            value=PARABOLA_DEFAULT_USE_WEIGHTS,
            label="Weight by 1/σ²",
            className="gp-sidebar-group",
        ),
        _max_half_width_block("parabola-max-half-width", _parabola_half_width_help_btn),
        _parabola_extrema_help_pop,
        _parabola_weights_help_pop,
        _parabola_half_width_help_pop,
    ],
    className="gp-sidebar bg-light border rounded shadow-sm",
)


def _parabola_live_processing_layout():
    """Fixed-slot grid for parabola processing view."""
    return dbc.Row(
        [
            dbc.Col(
                html.Div(
                    id={"type": "parabola-live-slot", "index": slot_idx},
                    children=parabola_live_slot_waiting(),
                ),
                width=CARD_COL_WIDTH,
                className="px-1 mb-2",
            )
            for slot_idx in range(PAGE_SIZE)
        ],
        id="parabola-live-graphs-container",
        className="g-2",
    )


graph_parabola = html.Div(
    [
        html.Div(id="parabola-finished-signal", style={"display": "none"}),
        html.Div(
            id="parabola-header-area",
            children=[
                html.Div(
                    [
                        html.H6("Parabola processing view", className="gp-card-title"),
                        dbc.Badge(
                            "Waiting for run",
                            color="secondary",
                            id="parabola-view-badge",
                            className="ms-2",
                        ),
                    ],
                    className="d-flex align-items-center",
                ),
            ],
            className="mb-1",
        ),
        html.Div(id="parabola-live-progress-label", className="small text-muted mb-3"),
        _parabola_live_processing_layout(),
        html.Div(
            id="parabola-final-review-container",
            style={"display": "none"},
            children=[
                html.Hr(className="my-4"),
                dbc.Card(
                    [
                        dbc.CardBody(
                            _timing_review_toolbar(
                                filename_id="parabola-export-filename",
                                filename_placeholder="results_parabola",
                                download_btn_id="parabola-save-file-btn",
                                select_all_id="parabola-select-all-btn",
                                unselect_all_id="parabola-unselect-all-btn",
                                prev_id="parabola-review-prev",
                                page_label_id="parabola-review-page-label",
                                next_id="parabola-review-next",
                            ),
                            className="gp-review-toolbar-body",
                        )
                    ],
                    className="bg-light mb-3",
                ),
                dbc.Row(id="parabola-graphs-container", className="g-2"),
            ],
        ),
        dcc.Download(id="parabola-download-results"),
        dcc.Store(id="store-parabola-results-data"),
    ],
    className="p-2",
)


def _oc_legend_below_plot() -> dict:
    """Returns Plotly legend and margin settings with the legend under the axes.

    Returns:
        dict: ``showlegend``, ``legend`` and ``margin`` for ``update_layout``.
    """
    return {
        "showlegend": True,
        "legend": dict(
            title_text="",
            orientation="h",
            yanchor="top",
            y=-0.28,
            xanchor="center",
            x=0.5,
            bgcolor="rgba(255,255,255,0.85)",
            borderwidth=0,
            itemsizing="constant",
            tracegroupgap=8,
        ),
        "margin": dict(l=50, r=20, t=60, b=90),
    }


def _oc_yaxis_title(axis_seconds: bool) -> str:
    """Returns the O-C vertical-axis title for days or seconds.

    Args:
        axis_seconds (bool): ``True`` to label the axis in seconds.

    Returns:
        str: ``O-C (seconds)`` or ``O-C (days)``.
    """
    return "O-C (seconds)" if axis_seconds else "O-C (days)"


def _oc_yaxis_layout(axis_seconds: bool) -> dict:
    """Builds y-axis layout so a unit switch drops a previous y-zoom.

    Plotly restores zoom from ``uirevision``. Layout ``uirevision`` stays with
    the plot payload so the cycle-axis zoom is kept; ``yaxis.uirevision``
    changes with days vs seconds so the vertical range autoranges.

    Args:
        axis_seconds (bool): ``True`` when the axis is in seconds.

    Returns:
        dict: Plotly ``yaxis`` keys (title, autorange, uirevision).
    """
    return {
        "title": _oc_yaxis_title(axis_seconds),
        "autorange": True,
        "uirevision": "oc-y-seconds" if axis_seconds else "oc-y-days",
    }


def _oc_empty_figure(*, axis_seconds: bool = False) -> go.Figure:
    """Returns a blank O-C axes figure before the first Plot.

    Args:
        axis_seconds (bool): ``True`` to label the empty axis in seconds.
    """
    fig = go.Figure()
    fig.update_layout(
        template="plotly_white",
        title=None,
        xaxis_title="Cycle number E",
        yaxis=_oc_yaxis_layout(axis_seconds),
        xaxis2=dict(
            overlaying="x",
            side="top",
            matches="x",
            title=f"Calculated {page_time_label()}",
            showgrid=False,
        ),
        margin=dict(l=50, r=20, t=60, b=50),
        showlegend=False,
        clickmode="event",
        hovermode="closest",
    )
    return fig


def _oc_source_title(source: str | None) -> str:
    """Returns the O-C card title for a ToM source.

    Args:
        source (str | None): ``gp``, ``mavka``, ``parabola``, or ``upload``.

    Returns:
        str: ``O-C (GP)``, ``O-C (MAVKA)``, ``O-C (parabola)``, or ``O-C (upload)``.
    """
    labels = {"gp": "GP", "mavka": "MAVKA", "parabola": "parabola", "upload": "upload"}
    key = str(source or "")
    if key in labels:
        return f"O-C ({labels[key]})"
    return "O-C"


# One marker colour per timing source (D3 qualitative palette, cycled).
OC_SOURCE_COLOURS = [
    "#1f77b4",
    "#ff7f0e",
    "#2ca02c",
    "#9467bd",
    "#8c564b",
    "#e377c2",
    "#17becf",
    "#bcbd22",
    "#7f7f7f",
    "#d62728",
]


def _oc_point_sources(payload: dict, n_points: int) -> list:
    """Returns the source label of every plotted O-C point.

    Args:
        payload (dict): ``compute_step1_oc`` payload.
        n_points (int): Number of plotted points.

    Returns:
        list: One label per point; ``None`` for all points when the payload has
        no source information.
    """
    stored = payload.get("point_source")
    if not stored or len(stored) != n_points:
        return [None] * n_points
    return list(stored)


def _build_oc_figure(
    payload: dict,
    *,
    fit_range: dict | None = None,
    period_correct: dict | None = None,
    axis_seconds: bool = False,
) -> go.Figure:
    """Builds the O-C Plotly figure from a ``compute_step1_oc`` payload.

    Args:
        payload (dict): Arrays and ephemeris metadata from the utils layer.
        fit_range (dict | None): Optional cycle-window store (vertical band).
        period_correct (dict | None): Optional linear-fit overlay samples.
        axis_seconds (bool): ``True`` to plot O-C and σ in seconds.

    Returns:
        plotly.graph_objects.Figure: O-C vs E with a calculated-time top axis
        and a Plotly legend under the plot.
    """
    cycle_e = np.asarray(payload["E"], dtype=float)
    oc_days = np.asarray(payload["OC"], dtype=float)
    mjd_obs = to_page_time(np.asarray(payload["jd_ext"], dtype=float))
    mjd_calc = to_page_time(np.asarray(payload["jd_calc"], dtype=float))
    sigma_jd = np.asarray(payload["sigma_jd"], dtype=float)
    y_scale = SECONDS_PER_DAY if axis_seconds else 1.0
    oc_plot = oc_days * y_scale
    sigma_plot = sigma_jd * y_scale
    if axis_seconds:
        hover = (
            "E: %{x:.0f}<br>"
            "O-C: %{y:.1f} s (%{customdata[0]:.6f} d)<br>"
            f"{page_time_label()} obs: %{{customdata[1]:.6f}}<br>"
            f"{page_time_label()} calc: %{{customdata[2]:.6f}}<br>"
            "σ: %{customdata[4]} s (%{customdata[3]} d)"
            "<extra></extra>"
        )
    else:
        hover = (
            "E: %{x:.0f}<br>"
            "O-C: %{y:.6f} d (%{customdata[0]:.1f} s)<br>"
            f"{page_time_label()} obs: %{{customdata[1]:.6f}}<br>"
            f"{page_time_label()} calc: %{{customdata[2]:.6f}}<br>"
            "σ: %{customdata[3]} d (%{customdata[4]} s)"
            "<extra></extra>"
        )
    # Hover strings: finite σ as numbers; missing σ as em dash (same fields).
    hover_custom: list[list] = []
    for i in range(len(cycle_e)):
        oc_s = float(oc_days[i] * SECONDS_PER_DAY)
        other_unit = float(oc_days[i]) if axis_seconds else oc_s
        row = [
            other_unit,
            float(mjd_obs[i]),
            float(mjd_calc[i]),
        ]
        if np.isfinite(sigma_jd[i]):
            row.extend(
                [
                    f"{float(sigma_jd[i]):.8f}",
                    f"{float(sigma_jd[i] * SECONDS_PER_DAY):.1f}",
                ]
            )
        else:
            row.extend(["—", "—"])
        hover_custom.append(row)

    sources = _oc_point_sources(payload, len(cycle_e))
    labels = list(dict.fromkeys(sources))
    multi = len(labels) > 1
    finite = np.isfinite(sigma_jd)
    fig = go.Figure()
    listed_in_legend: set[str] = set()
    for label_index, label in enumerate(labels):
        in_source = np.array([item == label for item in sources])
        marker_style = dict(size=8)
        if multi:
            marker_style["color"] = OC_SOURCE_COLOURS[
                label_index % len(OC_SOURCE_COLOURS)
            ]
        trace_name = str(label) if multi else "O-C"
        for with_sigma in (True, False):
            mask = in_source & (finite if with_sigma else ~finite)
            if not np.any(mask):
                continue
            trace = dict(
                x=cycle_e[mask],
                y=oc_plot[mask],
                mode="markers",
                marker=marker_style,
                customdata=[hover_custom[i] for i in np.where(mask)[0]],
                hovertemplate=hover,
                name=trace_name,
                legendgroup=trace_name,
            )
            if with_sigma:
                trace["error_y"] = dict(
                    type="data",
                    array=sigma_plot[mask],
                    visible=True,
                    thickness=1,
                    width=3,
                    color="grey",
                )
            trace["showlegend"] = trace_name not in listed_in_legend
            if trace["showlegend"]:
                listed_in_legend.add(trace_name)
            fig.add_trace(go.Scatter(**trace))
    window = normalize_fit_range(fit_range)
    if window is not None:
        fig.add_vrect(
            x0=window[0],
            x1=window[1],
            fillcolor="rgba(13, 110, 253, 0.10)",
            line_width=0,
            layer="below",
        )
    if period_correct:
        line_e = period_correct.get("line_e") or []
        line_oc = period_correct.get("line_oc") or []
        if len(line_e) >= 2 and len(line_oc) >= 2:
            line_y = [float(value) * y_scale for value in line_oc]
            if axis_seconds:
                fit_hover = (
                    "Linear fit<br>E: %{x:.1f}<br>O-C: %{y:.1f} s" "<extra></extra>"
                )
            else:
                fit_hover = (
                    "Linear fit<br>E: %{x:.1f}<br>O-C: %{y:.6f} d" "<extra></extra>"
                )
            fig.add_trace(
                go.Scatter(
                    x=line_e,
                    y=line_y,
                    mode="lines",
                    line=dict(color="#c0392b", width=2),
                    name="Linear fit",
                    showlegend=True,
                    hovertemplate=fit_hover,
                )
            )
    e_min = float(np.min(cycle_e))
    e_max = float(np.max(cycle_e))
    tick_e = np.array([e_min]) if e_min == e_max else np.linspace(e_min, e_max, 6)
    t0_jd = float(payload["t0_jd"])
    p0 = float(payload["p0"])
    tick_mjd = [absolute_jd_to_display_mjd(t0_jd + float(e) * p0, jd0) for e in tick_e]
    fig.update_layout(
        title=None,
        xaxis=dict(title="Cycle number E"),
        xaxis2=dict(
            overlaying="x",
            side="top",
            matches="x",
            title=f"Calculated {page_time_label()}",
            tickmode="array",
            tickvals=tick_e.tolist(),
            ticktext=[f"{value:.2f}" for value in tick_mjd],
            showgrid=False,
        ),
        yaxis=_oc_yaxis_layout(axis_seconds),
        template="plotly_white",
        clickmode="event",
        hovermode="closest",
        uirevision=payload.get("figure_revision") or "oc",
        **_oc_legend_below_plot(),
    )
    return fig


def _oc_fit_range_status_text(payload: dict | None, fit_range: dict | None) -> str:
    """Builds the fit-range caption from plotted O-C points.

    Args:
        payload (dict | None): Last plotted O-C store.
        fit_range (dict | None): Cycle-window store.

    Returns:
        str: Status line, or empty before the first Plot.
    """
    if not payload:
        return ""
    cycle_e = np.asarray(payload["E"], dtype=float)
    jd_ext = np.asarray(payload["jd_ext"], dtype=float)
    window = normalize_fit_range(fit_range)
    if window is None:
        return "Fit range: full O-C"
    mask = mask_by_cycle_range(cycle_e, window[0], window[1])
    if not np.any(mask):
        return (
            f"Fit range: E {window[0]:.1f}–{window[1]:.1f} "
            "(no points in this window)"
        )
    mjd_obs = to_page_time(jd_ext[mask])
    return (
        f"Fit range: E {window[0]:.1f}–{window[1]:.1f} "
        f"({page_time_label()} obs {float(np.min(mjd_obs)):.2f}–{float(np.max(mjd_obs)):.2f})"
    )


def _oc_period_correct_status_text(result: dict | None) -> str:
    """Builds the proposed-ephemeris caption after Correct period.

    Args:
        result (dict | None): ``correct_period_from_oc_payload`` store.

    Returns:
        str: Status line, or empty when there is no proposal.
    """
    if not result:
        return ""
    epoch_mjd = display_epoch_offset(result["t0_corrected_jd"], jd0)
    return (
        f"N = {int(result['n_points'])}; "
        f"slope S = {float(result['slope_oc_vs_jd']):.3e}; "
        f"proposed P = {float(result['p_corrected']):.10f} d "
        f"(ΔP = {float(result['delta_p']):+.3e} d); "
        f"proposed Epoch = {epoch_mjd:.6f}; "
        f"RMS = {float(result['rms_d']):.6f} d; "
        f"{int(result['n_iter'])} iterations."
    )


def _render_oc_shift_list(rows: list | None) -> list:
    """Builds sidebar rows for stored cycle corrections.

    Args:
        rows (list | None): ``{at_mjd, delta_e}`` dicts.

    Returns:
        list: Dash children for ``oc-cycle-shift-list``.
    """
    if not rows:
        return [html.P("No cycle corrections.", className="text-muted small mb-0")]
    items = []
    for index, row in enumerate(rows):
        delta = int(row["delta_e"])
        sign = f"+{delta}" if delta >= 0 else str(delta)
        items.append(
            html.Div(
                [
                    html.Span(f"at ≥ {float(row['at_mjd']):.2f}, ΔE = {sign}"),
                    dbc.Button(
                        "Remove",
                        id={"type": "oc-shift-remove", "index": index},
                        color="link",
                        size="sm",
                    ),
                ],
                className="gp-sidebar-heading-row",
            )
        )
    return items


sidebar_oc = html.Div(
    [
        html.Div(
            [
                html.Label("ToM source", className="gp-section-label mb-0"),
                html.Div(_oc_source_help_btn, className="lc-discovery-field-help"),
            ],
            className="gp-sidebar-heading-row",
        ),
        dbc.RadioItems(
            id="oc-tom-source",
            options=[
                {"label": "Gaussian Process", "value": "gp"},
                {"label": "MAVKA", "value": "mavka"},
                {"label": "Parabola", "value": "parabola"},
                {"label": "Upload", "value": "upload"},
            ],
            value="gp",
            className="gp-sidebar-group",
        ),
        html.Div(
            [
                upload_slot("upload-oc-toms", "Load timings", "oc-toms", multiple=True),
                upload_detail_collapse("oc-toms"),
                dbc.Switch(
                    id="oc-toms-append-switch",
                    value=False,
                    label="Append to loaded timings",
                    className="mt-1",
                ),
                dbc.Button(
                    "Clear loaded timings",
                    id="oc-toms-clear-btn",
                    color="link",
                    size="sm",
                    className="p-0",
                ),
            ],
            className="gp-sidebar-group",
        ),
        html.Div(
            [
                html.Label("Trial ephemeris", className="gp-section-label mb-0"),
                html.Div(_oc_ephemeris_help_btn, className="lc-discovery-field-help"),
            ],
            className="gp-sidebar-heading-row",
        ),
        dbc.InputGroup(
            [
                dbc.InputGroupText("P"),
                dbc.Input(
                    id="oc-input-period",
                    type="number",
                    placeholder="Period (days)",
                ),
            ],
            size="sm",
            className="gp-sidebar-group",
        ),
        dbc.InputGroup(
            [
                dbc.InputGroupText(page_epoch_addon_label()),
                dbc.Input(
                    id="oc-input-epoch",
                    type="number",
                    placeholder=page_time_label(),
                ),
            ],
            size="sm",
            className="gp-sidebar-group",
        ),
        dbc.Button(
            "Take from lightcurve",
            id="oc-take-from-lc-btn",
            color="secondary",
            outline=True,
            size="sm",
            className="gp-sidebar-group",
        ),
        html.Div(
            [
                html.Label("Period correction", className="gp-section-label mb-0"),
                html.Div(
                    _oc_period_correct_help_btn,
                    className="lc-discovery-field-help",
                ),
            ],
            className="gp-sidebar-heading-row",
        ),
        html.Div(
            id="oc-period-correct-status",
            className="small text-muted",
        ),
        html.Div(
            [
                dbc.Button(
                    "Correct period",
                    id="oc-correct-period-btn",
                    color="primary",
                    size="sm",
                    className="w-100",
                    disabled=True,
                ),
                dbc.Button(
                    "Adopt ephemeris",
                    id="oc-adopt-ephemeris-btn",
                    color="secondary",
                    outline=True,
                    size="sm",
                    className="w-100",
                    disabled=True,
                ),
            ],
            className="gp-sidebar-btn-stack gp-sidebar-group",
        ),
        html.Div(
            id="oc-period-correct-feedback",
            className="gp-export-feedback",
        ),
        html.Div(
            [
                html.Label("Cycle corrections", className="gp-section-label mb-0"),
                html.Div(_oc_shift_help_btn, className="lc-discovery-field-help"),
            ],
            className="gp-sidebar-heading-row",
        ),
        dbc.InputGroup(
            [
                dbc.InputGroupText("At ≥"),
                dbc.Input(
                    id="oc-shift-at-time",
                    type="number",
                    placeholder=page_time_label(),
                ),
            ],
            size="sm",
            className="gp-sidebar-group",
        ),
        dbc.InputGroup(
            [
                dbc.InputGroupText("ΔE"),
                dbc.Input(
                    id="oc-shift-delta-e",
                    type="number",
                    step=1,
                    placeholder="±1",
                ),
            ],
            size="sm",
            className="gp-sidebar-group",
        ),
        dbc.Button(
            "Add",
            id="oc-shift-add-btn",
            color="primary",
            size="sm",
            className="gp-sidebar-group",
        ),
        html.Div(id="oc-cycle-shift-list", className="gp-sidebar-group"),
        html.Div(id="oc-sidebar-feedback", className="gp-export-feedback"),
        dbc.Button(
            "Plot",
            id="oc-plot-btn",
            color="primary",
            size="sm",
            className="w-100 gp-sidebar-group",
        ),
        html.Div(
            [
                html.Label("Export", className="gp-section-label"),
                dbc.InputGroup(
                    [
                        dbc.Input(
                            id="oc-export-filename",
                            placeholder="results_oc",
                            type="text",
                            value="results_oc",
                        ),
                        dbc.Button(
                            "Download",
                            id="oc-download-btn",
                            color="primary",
                            size="sm",
                        ),
                    ],
                    size="sm",
                    className="gp-export-group",
                ),
            ],
            className="gp-sidebar-block gp-export-stack",
        ),
        _oc_source_help_pop,
        _oc_ephemeris_help_pop,
        _oc_shift_help_pop,
        _oc_period_correct_help_pop,
        dcc.Download(id="oc-download-results"),
        dcc.Store(id="store-oc-uploaded-toms"),
        dcc.Store(id="store-oc-cycle-shifts", data=[]),
        dcc.Store(id="store-oc-plot-data"),
        dcc.Store(id="store-oc-fit-range", data=FIT_RANGE_DISABLED),
        dcc.Store(id="store-oc-period-correct"),
    ],
    className="gp-sidebar bg-light border rounded shadow-sm",
)


graph_oc = html.Div(
    [
        html.Div(
            [
                html.H6(
                    _oc_source_title("gp"),
                    id="oc-view-title",
                    className="gp-card-title",
                ),
            ],
            className="mb-1",
        ),
        html.Div(
            [
                html.Div(
                    [
                        dbc.Switch(
                            id="oc-axis-seconds-switch",
                            label="day /sec",
                            value=False,
                        ),
                        dbc.Button(
                            "Use visible range",
                            id="oc-use-visible-range-btn",
                            color="primary",
                            size="sm",
                            disabled=True,
                        ),
                        dbc.Button(
                            "Restore full O-C",
                            id="oc-restore-full-btn",
                            color="secondary",
                            outline=True,
                            size="sm",
                            disabled=True,
                        ),
                    ],
                    className="gp-plot-toolbar-cluster",
                ),
                html.Div(
                    id="oc-fit-range-status",
                    className="small text-muted",
                ),
                html.Div(
                    id="oc-fit-range-feedback",
                    className="gp-plot-toolbar-feedback",
                ),
            ],
            className="gp-plot-toolbar",
        ),
        html.Div(id="oc-plot-feedback", className="gp-export-feedback"),
        dcc.Graph(
            id="oc-graph",
            figure=_oc_empty_figure(),
            className="gp-prep-graph",
            config={"displaylogo": False},
        ),
    ],
    className="p-2",
)


def layout():
    return dbc.Container(
        [
            # --- HEADER SECTION ---
            dbc.Row(
                [
                    dbc.Col(
                        html.H1(
                            "Lightcurve Extrema Modeller",
                            className="gp-page-title",
                        ),
                        width="auto",
                    ),
                    dbc.Col(
                        dbc.Button(
                            [
                                html.I(className="bi bi-question-circle me-2"),
                                "About",
                            ],
                            id="open-help",
                            color="secondary",
                            outline=True,
                            className="gp-page-about-btn",
                        ),
                        width="auto",
                        className="ms-auto d-flex align-items-center",
                    ),
                ],
                className="gp-page-header align-items-center",
            ),
            # --- PAGE ABOUT + ACCORDION HELP ---
            dbc.Modal(
                [
                    dbc.ModalHeader(dbc.ModalTitle("About")),
                    dbc.ModalBody(dcc.Markdown(PAGE_ABOUT_MARKDOWN)),
                    dbc.ModalFooter(
                        dbc.Button(
                            "Close",
                            id="close-help",
                            color="secondary",
                            size="sm",
                            className="ms-auto",
                            n_clicks=0,
                        )
                    ),
                ],
                id="help-modal",
                size="lg",
                is_open=False,
            ),
            *[_accordion_help_modal(spec) for spec in _ACCORDION_HELP_SPECS],
            _accordion_help_proxies(),
            dcc.Store(id="store-gp-user-tab-id", **SESSION_STORE),
            dcc.Store(id="store-gp-lc-revision", **SESSION_STORE),
            dcc.Store(id="store-gp-lc-filename", **SESSION_STORE),
            dcc.Store(id="store-gp-view-mode", **SESSION_STORE),
            dcc.Store(id="store-gp-prep-switches", **SESSION_STORE),
            dcc.Store(id="store-gp-prep-working-window", data=WORKING_WINDOW_DISABLED),
            dcc.Store(id="store-intervals-data", **SESSION_STORE),
            dcc.Store(id="store-gp-interval-pick-bands"),
            dcc.Store(id="store-gp-intervals-marked", data=[]),
            dcc.Store(id="store-gp-prep-mark-selection"),
            # Short token bumped on every prep replot. Clientside binders listen to
            # this instead of 'prep-graph.figure' so they are not handed the whole
            # figure (about 0.9 MB folded) on every redraw.
            dcc.Store(id="store-gp-prep-render-token", data=""),
            dcc.Store(id="store-gp-trend-click"),
            dcc.Store(id="store-gp-trend-line"),
            dcc.Store(id="store-active-intervals-name", **SESSION_STORE),
            dcc.Store(
                id="scale-calc-trigger", data=0
            ),  # Incremented by Guess parameters only
            # --- 2. GLOBAL DATA HUB
            html.Div(
                [
                    html.Div(
                        [
                            upload_slot("upload-lc", "Load lightcurve", "lc"),
                            upload_slot(
                                "upload-intervals", "Load intervals", "intervals"
                            ),
                        ],
                        className="gp-data-bar",
                    ),
                    upload_detail_collapse("lc"),
                    upload_detail_collapse("intervals"),
                    html.Div(id="gp-lc-photcal-alert", className="gp-lc-photcal-alert"),
                ],
                className="gp-data-hub",
            ),
            # --- 3. THE WORKFLOW ACCORDION ---
            dbc.Accordion(
                [
                    dbc.AccordionItem(
                        item_id=ACCORDION_LC_ITEM_ID,
                        title=_accordion_title_with_help(
                            _ACCORDION_HELP_BY_INDEX["lc"]
                        ),
                        children=[
                            dbc.Row(
                                [
                                    # Sidebar (Column 1 - Fixed)
                                    dbc.Col(sidebar_lc, width=3),
                                    # Working Area (Column 2 & 3 combined into a Flex container)
                                    dbc.Col(
                                        [
                                            html.Div(
                                                [
                                                    # Graph Area (Grows automatically)
                                                    html.Div(
                                                        [graph_lc, registry_toggle_btn],
                                                        className="gp-prep-workspace-plot",
                                                    ),
                                                    # Registry Area (Collapses horizontally)
                                                    dbc.Collapse(
                                                        intervals_registry,
                                                        id="registry-collapse",
                                                        is_open=False,
                                                        dimension="width",
                                                        className="gp-registry-collapse",
                                                    ),
                                                ],
                                                className="gp-prep-workspace",
                                            )
                                        ],
                                        width=9,
                                    ),
                                    # dbc.Col(graph_lc, width=6),
                                    # dbc.Col(intervals_registry, width=3),  # COLUMN 3: THE REGISTRY TABLE (intervals)
                                ]
                            ),
                        ],
                    ),
                    # --- STEP 2: ANALYSIS (The "Monster") ---
                    dbc.AccordionItem(
                        item_id="accordion-gp",
                        title=_accordion_title_with_help(
                            _ACCORDION_HELP_BY_INDEX["gp"]
                        ),
                        children=[
                            dbc.Row(
                                [
                                    dbc.Col(sidebar_gp, width=3),
                                    dbc.Col(graph_gp, width=9),
                                ]
                            ),
                            html.Div(id="main-analysis-wrapper"),
                        ],
                    ),
                    dbc.AccordionItem(
                        item_id="accordion-mavka",
                        title=_accordion_title_with_help(
                            _ACCORDION_HELP_BY_INDEX["mavka"]
                        ),
                        children=[
                            dbc.Row(
                                [
                                    dbc.Col(sidebar_mavka, width=3),
                                    dbc.Col(graph_mavka, width=9),
                                ]
                            ),
                        ],
                    ),
                    dbc.AccordionItem(
                        item_id="accordion-parabola",
                        title=_accordion_title_with_help(
                            _ACCORDION_HELP_BY_INDEX["parabola"]
                        ),
                        children=[
                            dbc.Row(
                                [
                                    dbc.Col(sidebar_parabola, width=3),
                                    dbc.Col(graph_parabola, width=9),
                                ]
                            ),
                        ],
                    ),
                    dbc.AccordionItem(
                        item_id="accordion-oc",
                        title=_accordion_title_with_help(
                            _ACCORDION_HELP_BY_INDEX["oc"]
                        ),
                        children=[
                            dbc.Row(
                                [
                                    dbc.Col(sidebar_oc, width=3),
                                    dbc.Col(graph_oc, width=9),
                                ]
                            ),
                        ],
                    ),
                ],
                id="main-workflow-accordion",
                always_open=True,  # Allows multiple items to stay open simultaneously
                active_item=[ACCORDION_LC_ITEM_ID],
            ),
        ],
        fluid=True,
        className="gp-page",
    )


# ===================== CALLBACKS ================================================


@callback(
    # region unfold
    Output("help-modal", "is_open"),
    [Input("open-help", "n_clicks"), Input("close-help", "n_clicks")],
    [State("help-modal", "is_open")],
    # endregion
)
def toggle_modal(n1, n2, is_open):
    """Opens or closes the page-level About modal.

    Args:
        n1: Clicks on the header About button.
        n2: Clicks on the modal Close button.
        is_open: Current modal state.

    Returns:
        bool: Toggled open state.
    """
    if n1 or n2:
        return not is_open
    return is_open


@callback(
    Output({"type": "gp-accordion-help-modal", "index": MATCH}, "is_open"),
    Input({"type": "gp-accordion-help-open", "index": MATCH}, "n_clicks"),
    Input({"type": "gp-accordion-help-close", "index": MATCH}, "n_clicks"),
    State({"type": "gp-accordion-help-modal", "index": MATCH}, "is_open"),
    prevent_initial_call=True,
)
def toggle_accordion_help_modal(n_open, n_close, is_open):
    """Opens or closes the help modal for one accordion item.

    Args:
        n_open: Clicks on the hidden proxy fired by the header ``?``.
        n_close: Clicks on the modal Close / Stop talking! button.
        is_open: Current modal state.

    Returns:
        bool: Toggled open state.
    """
    if n_open or n_close:
        return not is_open
    return is_open


# --- Open/Close registry is owned by render_registry (open only with content ready)


@callback(
    # region unfold
    Output("legend-collapse", "is_open"),
    Output("toggle-legend-btn", "children"),
    Input("toggle-legend-btn", "n_clicks"),
    State("legend-collapse", "is_open"),
    prevent_initial_call=True,
    # endregion
)
def toggle_gp_legend(n_clicks, is_open):
    if is_open:
        return False, "Show legend"
    return True, "Hide legend"


@callback(
    Output("mavka-legend-collapse", "is_open"),
    Output("toggle-mavka-legend-btn", "children"),
    Input("toggle-mavka-legend-btn", "n_clicks"),
    State("mavka-legend-collapse", "is_open"),
    prevent_initial_call=True,
)
def toggle_mavka_legend(n_clicks, is_open):
    """Shows or hides the MAVKA fit legend in the sidebar."""
    if is_open:
        return False, "Show legend"
    return True, "Hide legend"


@callback(
    Output("parabola-legend-collapse", "is_open"),
    Output("toggle-parabola-legend-btn", "children"),
    Input("toggle-parabola-legend-btn", "n_clicks"),
    State("parabola-legend-collapse", "is_open"),
    prevent_initial_call=True,
)
def toggle_parabola_legend(n_clicks, is_open):
    """Shows or hides the parabola fit legend in the sidebar."""
    if is_open:
        return False, "Show legend"
    return True, "Hide legend"


# ------ lightcurve visualisation -------
@callback(
    # region unfold
    Output("prep-graph", "figure"),
    Output("store-gp-interval-pick-bands", "data"),
    Output("store-gp-intervals-marked", "data"),
    Output("store-gp-prep-render-token", "data"),
    Input("store-gp-lc-revision", "data"),
    Input("store-gp-user-tab-id", "data"),
    Input("store-intervals-data", "data"),
    Input("folding-switch", "value"),
    Input("view-mode-radio", "value"),
    Input("gp_time_axis_switch", "value"),
    Input("gp-prep-show-errorbars", "value"),
    Input("store-gp-prep-working-window", "data"),
    # Marking is applied clientside by recolouring the band shapes in place, so
    # a mark must never trigger a replot. State, not Input.
    State("store-gp-intervals-marked", "data"),
    Input("gp-fold-ephemeris-mode", "value"),
    State("input-period", "value"),
    State("input-epoch", "value"),
    State("input-oc-a", "value"),
    State("input-oc-b", "value"),
    State("input-oc-c", "value"),
    State("prep-graph", "relayoutData"),
    # endregion
)
def update_prep_graph(
    _revision,
    user_tab_id,
    intervals_data,
    folding_on,
    view_mode,
    time_axis_mode,
    show_prep_errorbars,
    working_window_store,
    marked_indices,
    fold_ephemeris_mode,
    period,
    epoch,
    oc_a,
    oc_b,
    oc_c,
    prep_relayout_data,
):
    # Bumped on every replot so the clientside binders can rebind their Plotly
    # listeners without being handed the figure itself.
    render_token = uuid.uuid4().hex[:8]
    lc_json_string = _read_gp_transport_json(user_tab_id)

    if not lc_json_string:
        return (
            go.Figure().update_layout(title="Upload data to see plot"),
            {"enabled": False, "axis": TIME_AXIS_MJD, "bands": []},
            [],
            render_token,
        )

    axis_mode = time_axis_mode or TIME_AXIS_MJD
    phase_view = bool(folding_on) and period and period > 0

    try:
        lc = unpack_json_for_gp_plot(lc_json_string, view_mode=view_mode)
    except Exception as e:
        logger.exception("Prep plot failed")
        fig = go.Figure()
        fig.update_layout(
            title=f"Could not plot lightcurve: {e}",
            template="plotly_white",
            margin=dict(l=40, r=20, t=60, b=40),
        )
        return (
            fig,
            {"enabled": False, "axis": axis_mode, "bands": []},
            [],
            render_token,
        )

    x_jd = np.asarray(lc["x"], dtype=float)
    y_data = lc["y"]
    err_data = lc["err"]

    working_window = normalize_working_window(working_window_store)
    if working_window is not None:
        try:
            x_jd, y_data, err_data = filter_plot_arrays_by_jd_window(
                x_jd,
                y_data,
                err_data,
                working_window["jd_min"],
                working_window["jd_max"],
            )
        except PipeException as exc:
            fig = go.Figure()
            fig.update_layout(
                title=str(exc),
                template="plotly_white",
                margin=dict(l=40, r=20, t=60, b=40),
            )
            return (
                fig,
                {"enabled": False, "axis": axis_mode, "bands": []},
                [],
                render_token,
            )

    # Error bars logic (off by default; large LC + triple phase copies is slow)
    error_y_logic = None
    if err_data is not None and show_prep_errorbars:
        error_y_logic = dict(
            type="data",
            array=err_data,
            visible=True,
            thickness=1,
            width=0,
            color="rgba(100, 100, 100, 0.3)",  # Subtle grey
        )

    if phase_view:
        t0_abs = absolute_jd_from_display_epoch(epoch, jd0)
        if t0_abs is None:
            t0_abs = float(np.nanmin(x_jd))
        fold_mode = fold_ephemeris_mode or FOLD_EPHEMERIS_CONSTANT
        oc_a_val = gp_parse_oc_coefficient(oc_a)
        oc_b_val = gp_parse_oc_coefficient(oc_b)
        oc_c_val = gp_parse_oc_coefficient(oc_c)
        try:
            if fold_mode == FOLD_EPHEMERIS_QUADRATIC_OC:
                phi = phases_from_quadratic_oc(
                    x_jd,
                    float(period),
                    t0_abs,
                    oc_a_val,
                    oc_b_val,
                    oc_c_val,
                )
                x_plot, y_plot, err_plot = build_extended_phase_plot_arrays_from_phi(
                    phi,
                    y_data,
                    err_data if show_prep_errorbars else None,
                )
                t0_label = display_epoch_offset(t0_abs, jd0)
                x_label = (
                    f"Phase (quadratic O-C; P={period} d, {page_epoch_addon_label()}={t0_label:.2f}; "
                    f"a={oc_a_val:g}, b={oc_b_val:g}, c={oc_c_val:g}; "
                    f"extended {EXTENDED_PHASE_XMIN}–{EXTENDED_PHASE_XMAX})"
                )
            else:
                x_plot, y_plot, err_plot = build_extended_phase_plot_arrays(
                    x_jd,
                    y_data,
                    err_data if show_prep_errorbars else None,
                    t0_abs,
                    float(period),
                )
                t0_label = display_epoch_offset(t0_abs, jd0)
                x_label = (
                    f"Phase (P={period} d, {page_epoch_addon_label()}={t0_label:.2f}; "
                    f"extended {EXTENDED_PHASE_XMIN}–{EXTENDED_PHASE_XMAX})"
                )
        except PipeException as exc:
            fig = go.Figure()
            fig.update_layout(
                title=str(exc),
                template="plotly_white",
                margin=dict(l=40, r=20, t=60, b=40),
            )
            return (
                fig,
                {"enabled": False, "axis": axis_mode, "bands": []},
                [],
                render_token,
            )
        if err_plot is not None and show_prep_errorbars:
            error_y_logic = dict(
                type="data",
                array=err_plot,
                visible=True,
                thickness=1,
                width=0,
                color="rgba(100, 100, 100, 0.3)",
            )
        else:
            error_y_logic = None
        x_data = x_plot
        y_data = y_plot
    else:
        ts = lc.get("timescale")
        ref = lc.get("refposition")
        x_data = absolute_jd_to_plot_x(x_jd, axis_mode, jd0, timescale=ts)
        x_label = time_axis_xaxis_title(
            axis_mode, ts, ref, numeric_scale_label=page_time_label()
        )

    fig = go.Figure()  # todo: use px.* stuff instead

    # Main data trace with error bars
    fig.add_trace(
        go.Scattergl(  # go.Scattergl (uses users GPU) is much faster and responsive than go.Scatter
            x=x_data,
            y=y_data,
            mode="markers",
            selectedpoints=None,
            # Define how points look when they AREN'T in a box (prevents dimming)
            unselected=dict(marker=dict(opacity=0.7, color="blue")),
            # Define how they look when they ARE in a box (while dragging)
            selected=dict(marker=dict(opacity=1.0, color="green")),
            # todo: add an user-option -- draw error bars or not (no error bars for TESS data please!)
            error_y=error_y_logic,  # <--- Error bars added here  this is very heavy thing to send to and from
            hoverinfo="none",
            marker=dict(
                size=4, color="blue", opacity=0.7, line=dict(width=0.5, color="White")
            ),
            name="Data",
        )
    )

    # Layout with UI Revision
    fig.update_layout(
        xaxis_title=x_label,
        yaxis_title=lc["y_label"],
        yaxis_autorange="reversed" if lc["is_mag"] else True,
        # xaxis_title=x_label,
        # yaxis_title="Magnitude" if view_mode == 'mag' else "Flux",
        # yaxis_autorange='reversed' if view_mode == 'mag' else True,
        margin=dict(l=10, r=10, t=20, b=40),
        template="plotly_white",
        dragmode="zoom",
        selectdirection="h",
        # A digest of the light curve means zoom only resets when a NEW file is
        # uploaded; adding an interval won't trigger a reset. The digest keeps the
        # transport string itself out of the figure payload.
        uirevision=(
            f"{transport_revision_token(lc_json_string)}_{view_mode}_{folding_on}_"
            f"{axis_mode}_{show_prep_errorbars}_{working_window_store}_"
            f"{fold_ephemeris_mode}_{oc_a}_{oc_b}_{oc_c}"
        ),
        # ------------------------------
        newshape=dict(line_color="red", line_width=3, opacity=0.5),
    )

    apply_time_xaxis_format(fig, phase_view=phase_view, time_axis_mode=axis_mode)
    if phase_view:
        fig.update_xaxes(range=[EXTENDED_PHASE_XMIN, EXTENDED_PHASE_XMAX])

    # Mark selected intervals (stored as absolute JD; display only in current axis)
    pick_bands = {"enabled": False, "axis": axis_mode, "bands": []}
    if intervals_data:
        # Bands are collected and assigned in one go: fig.add_shape/add_vrect
        # re-validate the whole shapes tuple per call, which is quadratic.
        band_shapes: list[dict] = []
        jd_window = None
        if working_window is not None:
            jd_window = (
                working_window["jd_min"],
                working_window["jd_max"],
            )
        if phase_view:
            # Folded bands carry no name and no marked styling: one interval maps
            # to several phase rectangles, so a mark cannot be shown. All mark
            # work is skipped here and 'pick_bands' stays disabled. Overlapping
            # phase copies are merged so stacked minima become a handful of SVG
            # rectangles, not one per interval. The marked set itself is left
            # untouched in its store and reappears on unfolding.
            t0_abs = absolute_jd_from_display_epoch(epoch, jd0)
            if t0_abs is None:
                t0_abs = float(np.nanmin(x_jd))
            fold_mode = fold_ephemeris_mode or FOLD_EPHEMERIS_CONSTANT
            oc_a_val = gp_parse_oc_coefficient(oc_a)
            oc_b_val = gp_parse_oc_coefficient(oc_b)
            oc_c_val = gp_parse_oc_coefficient(oc_c)
            phase_segments: list[tuple[float, float]] = []
            for interval in intervals_data:
                if jd_window is not None and not interval_overlaps_jd_window(
                    interval, jd_window[0], jd_window[1]
                ):
                    continue
                if fold_mode == FOLD_EPHEMERIS_QUADRATIC_OC:
                    vrect_bounds = phase_vrect_bounds_extended_quadratic(
                        interval[0],
                        interval[1],
                        float(period),
                        t0_abs,
                        oc_a_val,
                        oc_b_val,
                        oc_c_val,
                    )
                else:
                    vrect_bounds = phase_vrect_bounds_extended(
                        interval[0], interval[1], t0_abs, float(period)
                    )
                phase_segments.extend(vrect_bounds)
            for x0, x1 in merge_overlapping_phase_segments(phase_segments):
                band_shapes.append(prep_interval_band_shape(x0, x1))
        else:
            ts = lc.get("timescale")
            pick_bands = build_unfolded_interval_pick_payload(
                intervals_data,
                time_axis_mode=axis_mode,
                display_epoch=jd0,
                timescale=ts,
                jd_window=jd_window,
            )
            marked_set = {
                int(i)
                for i in (marked_indices if isinstance(marked_indices, list) else [])
                if 0 <= int(i) < len(intervals_data)
            }
            for index, interval in enumerate(intervals_data):
                if jd_window is not None and not interval_overlaps_jd_window(
                    interval, jd_window[0], jd_window[1]
                ):
                    continue
                x0, x1 = absolute_jd_to_plot_x(
                    [interval[0], interval[1]], axis_mode, jd0, timescale=ts
                )
                band_shapes.append(
                    prep_interval_band_shape(
                        x0,
                        x1,
                        name=interval_shape_name(index),
                        marked=index in marked_set,
                    )
                )
        fig.update_layout(shapes=band_shapes)

    triggered = callback_context.triggered
    if triggered:
        trigger_id = triggered[0]["prop_id"].split(".")[0]
        if trigger_id == "store-intervals-data":
            if working_window is None:
                apply_plot_relayout_ranges_to_figure(
                    fig,
                    prep_relayout_data,
                    preserve_x=not phase_view,
                )

    if working_window is not None and not phase_view:
        ts = lc.get("timescale")
        wx0, wx1 = absolute_jd_to_plot_x(
            [working_window["jd_min"], working_window["jd_max"]],
            axis_mode,
            jd0,
            timescale=ts,
        )
        fig.update_xaxes(range=[wx0, wx1], autorange=False)

    return fig, pick_bands, no_update, render_token


clientside_callback(
    ClientsideFunction(namespace="gpOc", function_name="applyIntervalMarkMode"),
    Output("prep-graph", "figure", allow_duplicate=True),
    Input("gp-interval-mark-mode", "value"),
    prevent_initial_call=True,
)

clientside_callback(
    ClientsideFunction(namespace="gpOc", function_name="syncPrepGraphConfig"),
    Output("prep-graph", "config"),
    Input("gp-interval-mark-mode", "value"),
    Input("gp-prep-trend-mode", "value"),
)

# Mark-band actions stay disabled until at least one band is marked
clientside_callback(
    ClientsideFunction(namespace="gpOc", function_name="reflectMarkedIntervalCount"),
    Output("btn-remove-marked-intervals", "disabled"),
    Output("btn-clear-interval-marks", "disabled"),
    Input("store-gp-intervals-marked", "data"),
)

# The trend actions are meaningless while the mode is off
clientside_callback(
    ClientsideFunction(namespace="gpOc", function_name="toggleTrendActions"),
    Output("gp-trend-actions", "className"),
    Input("gp-prep-trend-mode", "value"),
)


@callback(
    Output("btn-remove-empty-intervals", "disabled"),
    Output("btn-clear-intervals", "disabled"),
    Input("store-intervals-data", "data"),
)
def reflect_registry_interval_count(intervals):
    """Enables list actions when at least one interval is registered.

    Args:
        intervals (list | None): Interval registry from ``store-intervals-data``.

    Returns:
        tuple: ``(remove_empty_disabled, clear_all_disabled)``.
    """
    count = len(intervals) if intervals else 0
    return count == 0, count == 0


@callback(
    Output("btn-restore-full-lc", "disabled"),
    Input("store-gp-prep-working-window", "data"),
)
def gate_restore_full_lightcurve(working_window_store):
    """Disables restore until a working range is active.

    Args:
        working_window_store: ``store-gp-prep-working-window`` payload.

    Returns:
        bool: ``True`` when restore should stay disabled.
    """
    return normalize_working_window(working_window_store) is None


@callback(
    Output("gp-prep-working-window-status", "children"),
    Input("store-gp-prep-working-window", "data"),
    Input("gp_time_axis_switch", "value"),
    State("store-gp-user-tab-id", "data"),
)
def describe_working_window(working_window_store, time_axis_mode, user_tab_id):
    """Shows whether prep uses the full light curve or a working JD window.

    Args:
        working_window_store: Working range store payload.
        time_axis_mode: Active prep plot time axis.
        user_tab_id: Session cache key for the working light curve.

    Returns:
        str: Sentence-case status for the sidebar.
    """
    window = normalize_working_window(working_window_store)
    if window is None:
        return "Full light curve (zoom changes the view only)."
    timescale = None
    lc_json_string = _read_gp_transport_json(user_tab_id)
    if lc_json_string:
        try:
            import json as _json

            meta = _json.loads(lc_json_string).get("meta") or {}
            timescale = meta.get("timescale")
        except (TypeError, ValueError, _json.JSONDecodeError):
            timescale = None
    start_label, end_label = format_interval_display_pair(
        window["jd_min"],
        window["jd_max"],
        time_axis_mode=time_axis_mode or TIME_AXIS_MJD,
        display_epoch=jd0,
        timescale=timescale,
    )
    return f"Working range: {start_label} – {end_label}"


@callback(
    Output("store-gp-prep-working-window", "data"),
    Output("gp-prep-working-window-feedback", "children"),
    Input("btn-use-visible-range", "n_clicks"),
    State("prep-graph", "relayoutData"),
    State("gp_time_axis_switch", "value"),
    State("folding-switch", "value"),
    State("store-gp-user-tab-id", "data"),
    prevent_initial_call=True,
)
def apply_visible_range_as_working_window(
    n_clicks,
    relayout_data,
    time_axis_mode,
    folding_on,
    user_tab_id,
):
    """Sets the prep working window from the current plot zoom.

    Args:
        n_clicks: Button click count.
        relayout_data: Latest prep graph relayout payload.
        time_axis_mode: Active time axis mode.
        folding_on: Phase folding checklist value.
        user_tab_id: Session cache key for the working light curve.

    Returns:
        tuple: Updated working window store and optional feedback alert.
    """
    lc_json_string = _read_gp_transport_json(user_tab_id)
    if not n_clicks or not lc_json_string:
        return dash.no_update, dash.no_update

    if gp_checklist_switch_is_on(folding_on):
        return (
            dash.no_update,
            status_alert(
                "Unfold the light curve before setting a working range from zoom.",
                "warning",
            ),
        )

    try:
        mode = time_axis_mode or TIME_AXIS_MJD
        jd_min, jd_max = jd_bounds_from_visible_plot(
            relayout_data,
            time_axis_mode=mode,
            display_epoch=jd0,
        )
        store_payload = build_working_window_store(jd_min, jd_max, lc_json_string)
    except PipeException as exc:
        return dash.no_update, status_alert(str(exc), "warning")

    if store_payload.get("enabled"):
        message = status_alert(
            "Prep plot and folding now use this time range only.", "success"
        )
    else:
        message = status_alert(
            "Visible range covers the full light curve; working range cleared.", "info"
        )
    return store_payload, message


@callback(
    Output("store-gp-prep-working-window", "data", allow_duplicate=True),
    Output("gp-prep-working-window-feedback", "children", allow_duplicate=True),
    Input("btn-restore-full-lc", "n_clicks"),
    prevent_initial_call=True,
)
def restore_full_lightcurve_working_window(n_clicks):
    """Clears the prep working window so the full light curve is used again.

    Args:
        n_clicks: Restore button click count.

    Returns:
        tuple: Disabled working window store and success feedback.
    """
    if not n_clicks:
        return dash.no_update, dash.no_update
    return (
        WORKING_WINDOW_DISABLED,
        status_alert("Full light curve restored for prep and folding.", "success"),
    )


clientside_callback(
    ClientsideFunction(namespace="gpOc", function_name="bindPrepGraphMarkSelect"),
    Output("store-gp-prep-mark-selection", "data", allow_duplicate=True),
    Input("store-gp-prep-render-token", "data"),
    prevent_initial_call="initial_duplicate",
)

# Click or drag on the green rectangles themselves. Recolour is clientside;
# no replot occurs until Remove marked.
clientside_callback(
    ClientsideFunction(
        namespace="gpOc", function_name="toggleIntervalMarksFromSelection"
    ),
    Output("store-gp-intervals-marked", "data", allow_duplicate=True),
    Input("store-gp-prep-mark-selection", "data"),
    State("store-gp-interval-pick-bands", "data"),
    State("store-gp-intervals-marked", "data"),
    prevent_initial_call=True,
)

clientside_callback(
    ClientsideFunction(namespace="gpOc", function_name="clearIntervalMarks"),
    Output("store-gp-intervals-marked", "data", allow_duplicate=True),
    Input("btn-clear-interval-marks", "n_clicks"),
    State("store-gp-interval-pick-bands", "data"),
    State("store-gp-intervals-marked", "data"),
    prevent_initial_call=True,
)

clientside_callback(
    ClientsideFunction(namespace="gpOc", function_name="applyTrendMode"),
    Output("prep-graph", "figure", allow_duplicate=True),
    Input("gp-prep-trend-mode", "value"),
    Input("folding-switch", "value"),
    prevent_initial_call="initial_duplicate",
)

clientside_callback(
    ClientsideFunction(namespace="gpOc", function_name="bindPrepGraphTrend"),
    Output("store-gp-trend-click", "data", allow_duplicate=True),
    Input("store-gp-prep-render-token", "data"),
    prevent_initial_call="initial_duplicate",
)

clientside_callback(
    ClientsideFunction(namespace="gpOc", function_name="processTrendClick"),
    Output("store-gp-trend-line", "data"),
    Input("store-gp-trend-click", "data"),
    State("gp-prep-trend-mode", "value"),
    State("folding-switch", "value"),
    State("store-gp-trend-line", "data"),
    prevent_initial_call=True,
)

clientside_callback(
    ClientsideFunction(namespace="gpOc", function_name="clearTrendLine"),
    Output("store-gp-trend-line", "data", allow_duplicate=True),
    Input("btn-clear-prep-trend", "n_clicks"),
    prevent_initial_call=True,
)

clientside_callback(
    ClientsideFunction(namespace="gpOc", function_name="restoreTrendPreviewFromStore"),
    Output("prep-graph", "figure", allow_duplicate=True),
    Input("store-gp-prep-render-token", "data"),
    State("store-gp-trend-line", "data"),
    State("gp-prep-trend-mode", "value"),
    prevent_initial_call="initial_duplicate",
)


@callback(
    Output("store-intervals-data", "data", allow_duplicate=True),
    Output("store-gp-intervals-marked", "data", allow_duplicate=True),
    Input("btn-remove-marked-intervals", "n_clicks"),
    State("store-intervals-data", "data"),
    State("store-gp-intervals-marked", "data"),
    prevent_initial_call=True,
)
def commit_remove_marked_intervals(n_clicks, intervals, marked):
    """Removes intervals marked on the prep plot (single server round-trip)."""
    if not n_clicks or not intervals or not marked:
        raise PreventUpdate
    return intervals_without_marked_indices(intervals, marked), []


@callback(
    Output("store-intervals-data", "data", allow_duplicate=True),
    Input("btn-remove-empty-intervals", "n_clicks"),
    State("store-intervals-data", "data"),
    State("store-gp-user-tab-id", "data"),
    prevent_initial_call=True,
)
def commit_remove_empty_intervals(n_clicks, intervals, user_tab_id):
    """Drops all point-free intervals in one store update (one prep replot)."""
    lc_json_string = _read_gp_transport_json(user_tab_id)
    if not n_clicks or not intervals or not lc_json_string:
        raise PreventUpdate
    drop = empty_interval_indices(intervals, lc_json_string)
    if not drop:
        raise PreventUpdate
    return intervals_without_marked_indices(intervals, drop)


@callback(
    Output("gp-quadratic-oc-fields", "className"),
    Input("gp-fold-ephemeris-mode", "value"),
)
def toggle_quadratic_oc_fields(fold_ephemeris_mode):
    """Shows O-C coefficient inputs only for quadratic fold mode.

    Args:
        fold_ephemeris_mode (str): ``constant`` or ``quadratic_oc``.

    Returns:
        str: CSS classes for the coefficient block.
    """
    base = "gp-sidebar-btn-stack"
    if fold_ephemeris_mode == FOLD_EPHEMERIS_QUADRATIC_OC:
        return base
    return f"{base} d-none"


@callback(
    Output("folding-switch", "value", allow_duplicate=True),
    Output("gp-fold-feedback", "children"),
    Input("folding-switch", "value"),
    State("input-period", "value"),
    prevent_initial_call=True,
)
def reject_fold_without_period(folding_on, period):
    """Blocks Fold when period is missing or not positive; restores the switch.

    The prep plot only enters phase view when ``period > 0``. Without this
    guard the Fold switch can sit on while the curve stays unfolded.

    Args:
        folding_on: ``folding-switch`` checklist value.
        period: Sidebar period in days, or empty.

    Returns:
        tuple: Cleared Fold checklist and a warning alert, or ``no_update`` /
        cleared feedback when Fold is off or period is valid.
    """
    if not gp_checklist_switch_is_on(folding_on):
        return no_update, None
    try:
        period_d = float(period) if period is not None and period != "" else None
    except (TypeError, ValueError):
        period_d = None
    if period_d is not None and period_d > 0:
        return no_update, None
    return (
        [],
        status_alert("Set a positive period (days) before folding.", "warning"),
    )


@callback(
    Output("gp-interval-mark-mode", "value"),
    Output("gp-interval-mark-mode", "options"),
    Output("gp-prep-trend-mode", "value"),
    Output("gp-prep-trend-mode", "options"),
    Input("folding-switch", "value"),
)
def disable_prep_interaction_modes_when_folded(folding_on):
    """Clear mark/trend modes when folded; both switches are unfolded-only."""
    if gp_checklist_switch_is_on(folding_on):
        return (
            [],
            gp_mark_mode_checklist_options(disabled=True),
            [],
            gp_trend_mode_checklist_options(disabled=True),
        )
    return (
        no_update,
        gp_mark_mode_checklist_options(disabled=False),
        no_update,
        gp_trend_mode_checklist_options(disabled=False),
    )


@callback(
    Output("store-gp-lc-revision", "data", allow_duplicate=True),
    Output("gp-trend-feedback", "children"),
    Output("store-gp-trend-line", "data", allow_duplicate=True),
    Output("gp-prep-trend-mode", "value", allow_duplicate=True),
    Input("btn-apply-prep-trend", "n_clicks"),
    State("store-gp-user-tab-id", "data"),
    State("store-gp-trend-line", "data"),
    State("view-mode-radio", "value"),
    State("gp_time_axis_switch", "value"),
    State("folding-switch", "value"),
    State("store-gp-prep-working-window", "data"),
    prevent_initial_call=True,
)
def commit_prep_linear_detrend(
    n_clicks,
    user_tab_id,
    trend_line,
    view_mode,
    time_axis_mode,
    folding_on,
    working_window_store,
):
    """Applies the user trend line to the cached working light curve."""
    lc_json_string = _read_gp_transport_json(user_tab_id)
    if not n_clicks or not lc_json_string:
        raise PreventUpdate
    if gp_checklist_switch_is_on(folding_on):
        return (
            no_update,
            status_alert(
                "Trend removal is only available on the unfolded light curve.",
                "warning",
            ),
            no_update,
            no_update,
        )
    if not trend_line or not trend_line.get("ready"):
        return (
            no_update,
            status_alert(
                "Click the prep plot once to place a trend line, then Apply.", "warning"
            ),
            no_update,
            no_update,
        )
    try:
        window = normalize_working_window(working_window_store)
        jd_bounds = observation_jd_bounds_tuple(window)
        updated = apply_manual_linear_detrend(
            lc_json_string,
            view_mode=view_mode or "mag",
            anchor_a=(trend_line["x0"], trend_line["y0"]),
            anchor_b=(trend_line["x1"], trend_line["y1"]),
            time_axis_mode=time_axis_mode or TIME_AXIS_MJD,
            display_epoch=jd0,
            jd_bounds=jd_bounds,
        )
        _write_gp_transport_json(user_tab_id, updated)
    except PipeException as exc:
        return (
            no_update,
            status_alert(str(exc), "warning"),
            no_update,
            no_update,
        )
    except Exception as exc:
        logger.exception("Prep trend removal failed")
        return (
            no_update,
            status_alert(f"Could not apply trend removal: {exc}", "danger"),
            no_update,
            no_update,
        )
    return (
        _bump_gp_lc_revision(),
        status_alert(
            (
                "Trend removed from the working range."
                if jd_bounds
                else "Trend removed from the working light curve."
            ),
            "success",
        ),
        None,
        [],
    )


# ------ Columns ----

clientside_callback(
    """function(n, isOpen) {
        if (!n) { return [window.dash_clientside.no_update, window.dash_clientside.no_update]; }
        const opened = !isOpen;
        return [opened, opened ? "bi bi-chevron-down" : "bi bi-chevron-right"];
    }""",
    Output("gp-columns-collapse", "is_open"),
    Output("gp-columns-icon", "className"),
    Input("gp-columns-toggle", "n_clicks"),
    State("gp-columns-collapse", "is_open"),
    prevent_initial_call=True,
)


# ------ Calibration ----

clientside_callback(
    """function(n, isOpen) {
        if (!n) { return [window.dash_clientside.no_update, window.dash_clientside.no_update]; }
        const opened = !isOpen;
        return [opened, opened ? "bi bi-chevron-down" : "bi bi-chevron-right"];
    }""",
    Output("gp-photcal-collapse", "is_open"),
    Output("gp-photcal-icon", "className"),
    Input("gp-photcal-toggle", "n_clicks"),
    State("gp-photcal-collapse", "is_open"),
    prevent_initial_call=True,
)


@callback(
    *[
        Output(_GP_PHOTCAL_IDS[key], "value", allow_duplicate=True)
        for key in _GP_PHOTCAL_FIELDS
    ],
    Input("store-gp-lc-revision", "data"),
    State("store-gp-user-tab-id", "data"),
    prevent_initial_call=True,
)
def show_gp_photcal_in_form(_revision, user_tab_id):
    """Shows the packet calibration in the editor, gaps filled with suggestions.

    Nothing is stored here; the user stores the values with Apply calibration.

    Args:
        _revision: Light-curve revision token (trigger only).
        user_tab_id: Session cache key.

    Returns:
        tuple: Values for the six editor fields.
    """
    transport = _read_gp_transport_json(user_tab_id)
    if not transport:
        raise PreventUpdate
    values = photcal_form_values_for_packet(transport)
    return tuple(values[key] for key in _GP_PHOTCAL_FIELDS)


@callback(
    *[
        Output(_GP_PHOTCAL_IDS[key], "value", allow_duplicate=True)
        for key in _GP_PHOTCAL_FIELDS
    ],
    Input(_GP_PHOTCAL_IDS["fill_missing"], "n_clicks"),
    *[State(_GP_PHOTCAL_IDS[key], "value") for key in _GP_PHOTCAL_FIELDS],
    prevent_initial_call=True,
)
def fill_gp_photcal_form(n_clicks, *current):
    """Fills empty editor fields with the suggested values (never overwrites).

    Args:
        n_clicks: Fill button clicks.
        *current: Current values of the six editor fields.

    Returns:
        tuple: Values for the six editor fields.
    """
    if not n_clicks:
        raise PreventUpdate
    before = {
        key: (
            ""
            if value is None
            and key in ("filter_name", "zp_flux_unit", "mag_sys", "flux_unit")
            else value
        )
        for key, value in zip(_GP_PHOTCAL_FIELDS, current)
    }
    after = fill_missing_photcal_form_values(before)
    return tuple(after[key] for key in _GP_PHOTCAL_FIELDS)


@callback(
    Output("store-gp-lc-revision", "data", allow_duplicate=True),
    Output("gp-lc-photcal-alert", "children", allow_duplicate=True),
    Input(_GP_PHOTCAL_IDS["apply"], "n_clicks"),
    *[State(_GP_PHOTCAL_IDS[key], "value") for key in _GP_PHOTCAL_FIELDS],
    State("store-gp-user-tab-id", "data"),
    prevent_initial_call=True,
)
def apply_gp_photcal(n_clicks, *states):
    """Writes the editor calibration into the cached transport packet.

    Bumps the light-curve revision so every view is rebuilt from the new calibration.

    Args:
        n_clicks: Apply button clicks.
        *states: Values of the six editor fields, then the session cache key.

    Returns:
        tuple: New revision token and a status alert.
    """
    *values, user_tab_id = states
    transport = _read_gp_transport_json(user_tab_id)
    if not n_clicks or not transport:
        raise PreventUpdate
    try:
        updated, warnings = apply_photcal_form_to_packet(
            transport, **dict(zip(_GP_PHOTCAL_FIELDS, values))
        )
        _write_gp_transport_json(user_tab_id, updated)
    except Exception as exc:
        logger.exception("GP calibration apply failed")
        return no_update, status_alert(
            f"Could not apply the calibration: {exc}", "danger"
        )
    warning_text = format_photcal_warning_message(warnings)
    alert = (
        status_alert(warning_text, "warning")
        if warning_text
        else status_alert("Calibration applied.", "success")
    )
    return _bump_gp_lc_revision(), alert


# ------ Lightcurve ----


@callback(
    Output("store-gp-user-tab-id", "data"),
    Output("store-gp-lc-revision", "data"),
    Output("store-gp-lc-filename", "data"),
    Output("store-gp-view-mode", "data"),
    Output("upload-lc-text", "children"),
    Output(upload_detail_id("lc"), "children"),
    Output("gp-lc-photcal-alert", "children"),
    Output("input-period", "value"),
    Output("input-epoch", "value"),
    Output("view-mode-radio", "value"),
    Output("store-gp-prep-working-window", "data", allow_duplicate=True),
    Output("gp-trend-feedback", "children", allow_duplicate=True),
    Output("gp-prep-working-window-feedback", "children", allow_duplicate=True),
    Output("main-workflow-accordion", "active_item", allow_duplicate=True),
    Output(_GP_COLUMN_IDS["photometry"], "options"),
    Output(_GP_COLUMN_IDS["photometry"], "value"),
    Output(_GP_COLUMN_IDS["time"], "options"),
    Output(_GP_COLUMN_IDS["time"], "value"),
    Output(_GP_COLUMN_IDS["label"], "options"),
    Output(_GP_COLUMN_IDS["label"], "value"),
    Output(_GP_COLUMN_IDS["error"], "children"),
    Output(_GP_COLUMN_IDS["accept_error"], "style"),
    Input("upload-lc", "contents"),
    Input(_GP_COLUMN_IDS["photometry"], "value"),
    Input(_GP_COLUMN_IDS["time"], "value"),
    Input(_GP_COLUMN_IDS["label"], "value"),
    Input(_GP_COLUMN_IDS["accept_error"], "n_clicks"),
    State("upload-lc", "filename"),
    State("main-workflow-accordion", "active_item"),
    State("store-gp-user-tab-id", "data"),
    prevent_initial_call=True,
    # endregion
)
def upload_lc(
    contents, photometry_col, time_col, label_col, _accept_clicks, filename, accordion_active,
    user_tab_id,
):
    """Ingests a light-curve file and opens Lightcurve and intervals on success.

    An upload keeps the raw file in the session cache and uses the default columns.
    A change in a column select reads that stored file again on the new columns;
    the page is reset as for a fresh upload.

    Args:
        contents: ``dcc.Upload`` file payload.
        photometry_col: Photometry column select value.
        time_col: Time column select value.
        label_col: Label column select value.
        _accept_clicks: Clicks on the button that accepts the suggested error column
            (trigger only).
        filename: Original upload filename.
        accordion_active: Current workflow accordion ``active_item``.
        user_tab_id: Existing session cache key, if any.

    Returns:
        tuple: Tab id, revision, LC filename, view mode, upload chip, folding
        fields, working-window reset, accordion open set, and the column
        controls. Failures leave the accordion unchanged. The short "metadata is
        missing" notice goes to the visible ``gp-lc-photcal-alert`` slot (not the
        ``?`` failure collapse); the calibration itself is reviewed in the
        Calibration collapse.
    """
    trigger = dash.ctx.triggered_id
    stored = None
    if trigger == "upload-lc":
        logger.info("Uploading lightcurve: %s", filename)
        if contents is None:
            raise PreventUpdate
        request = (None, None, None, None)
    else:
        stored = read_page_blob(GP_PAGE_NAMESPACE, user_tab_id, GP_UPLOAD_CHOICE_BLOB)
        if not stored:
            raise PreventUpdate
        request = column_request(
            changed_control(_GP_COLUMN_PREFIX, trigger),
            photometry_col,
            time_col,
            label_col,
            stored["choice"],
        )
        if request is None:
            raise PreventUpdate
        filename = stored.get("filename")
        logger.info("Reading %s again on columns %s", filename, request)
    try:
        if stored is None:
            content_type, content_string = contents.split(",")
            decoded = base64.b64decode(content_string)
        else:
            decoded = read_page_bytes(GP_PAGE_NAMESPACE, user_tab_id, GP_UPLOAD_RAW_BLOB)
            if decoded is None:
                raise PipeException(
                    "The uploaded file is no longer kept for this tab; upload it again."
                )

        lc_json_string, choice = pack_uploaded_lightcurve_with_choice(
            decoded,
            filename,
            photometry=request[0],
            time=request[1],
            label=request[2],
            error=request[3],
        )
        packet = json.loads(lc_json_string)
        lc_json_string = json.dumps(packet)
        tab_id = _write_gp_transport_json(user_tab_id, lc_json_string)
        if stored is None:
            write_page_bytes(GP_PAGE_NAMESPACE, tab_id, GP_UPLOAD_RAW_BLOB, decoded)
        choice_payload = column_choice_payload(choice)
        write_page_blob(
            GP_PAGE_NAMESPACE,
            tab_id,
            GP_UPLOAD_CHOICE_BLOB,
            {"filename": filename or "uploaded", "choice": choice_payload},
        )
        revision = _bump_gp_lc_revision()
        period, epoch_abs, active_domain = folding_metadata_from_transport(
            lc_json_string
        )
        epoch_display = (
            display_epoch_offset(epoch_abs, jd0) if epoch_abs is not None else None
        )
        source_name = filename or "uploaded"
        view_mode = active_domain if active_domain in ("mag", "flux") else "mag"
        readiness_text = " ".join(
            part
            for part in (
                column_choice_message(choice),
                readiness_message(packet["meta"].get(METADATA_KEY_READINESS)),
            )
            if part
        )
        photcal_alert = status_alert(readiness_text, "info") if readiness_text else None

        return (
            tab_id,
            revision,
            source_name,
            view_mode,
            _gp_upload_status(source_name, tone="ok"),
            None,
            photcal_alert,
            period,
            epoch_display,
            view_mode,
            WORKING_WINDOW_DISABLED,
            None,
            None,
            _active_items_opening_lc(accordion_active),
            *column_choice_outputs(choice_payload),
        )

    except Exception as e:
        logger.error("Failed to process file: %s", filename)
        logger.error(traceback.format_exc())

        if stored is not None:
            # A column switch failed: keep the current curve, put the selects back.
            return (
                *(dash.no_update,) * 6,
                status_alert(
                    f"Could not use these columns: {format_user_upload_error(e)}",
                    "warning",
                ),
                *(dash.no_update,) * 7,
                *column_choice_outputs(stored["choice"]),
            )
        return (
            dash.no_update,
            dash.no_update,
            dash.no_update,
            dash.no_update,
            _gp_upload_status(filename, tone="error"),
            upload_failure_detail(
                "Lightcurve upload failed",
                format_user_upload_error(e),
            ),
            None,
            dash.no_update,
            dash.no_update,
            dash.no_update,
            dash.no_update,
            dash.no_update,
            dash.no_update,
            dash.no_update,
            *(dash.no_update,) * N_COLUMN_CHOICE_OUTPUTS,
        )


@callback(
    Output(_GP_COLUMN_IDS["photometry"], "options", allow_duplicate=True),
    Output(_GP_COLUMN_IDS["photometry"], "value", allow_duplicate=True),
    Output(_GP_COLUMN_IDS["time"], "options", allow_duplicate=True),
    Output(_GP_COLUMN_IDS["time"], "value", allow_duplicate=True),
    Output(_GP_COLUMN_IDS["label"], "options", allow_duplicate=True),
    Output(_GP_COLUMN_IDS["label"], "value", allow_duplicate=True),
    Output(_GP_COLUMN_IDS["error"], "children", allow_duplicate=True),
    Output(_GP_COLUMN_IDS["accept_error"], "style", allow_duplicate=True),
    Input("store-gp-user-tab-id", "data"),
    prevent_initial_call="initial_duplicate",
)
def restore_gp_column_choice(user_tab_id):
    """Refills the column selects from the session cache after a page reload.

    The upload callback sees the selects showing the stored choice and does nothing.

    Args:
        user_tab_id (str, optional): Browser tab id from session storage.

    Returns:
        tuple: Column select options and values, and the error-column text.

    Raises:
        PreventUpdate: When no upload is stored for this tab.
    """
    stored = read_page_blob(GP_PAGE_NAMESPACE, user_tab_id, GP_UPLOAD_CHOICE_BLOB)
    if not stored or not has_cached_lc(GP_PAGE_NAMESPACE, user_tab_id):
        raise PreventUpdate
    return column_choice_outputs(stored.get("choice"))


@callback(
    Output("upload-lc-text", "children", allow_duplicate=True),
    Input("store-gp-lc-filename", "data"),
    prevent_initial_call="initial_duplicate",
)
def restore_gp_lc_filename_chip(stored_name):
    """Refills the light-curve upload chip from session storage.

    Args:
        stored_name (str, optional): Original upload file name.

    Returns:
        dash component: File-name chip.

    Raises:
        PreventUpdate: When no filename is stored.
    """
    if not stored_name or not str(stored_name).strip():
        raise PreventUpdate
    logger.info("GP restored light-curve filename chip from session store.")
    return _gp_upload_status(str(stored_name), tone="ok")


@callback(
    Output("input-period", "value", allow_duplicate=True),
    Output("input-epoch", "value", allow_duplicate=True),
    Output("view-mode-radio", "value", allow_duplicate=True),
    Input("store-gp-user-tab-id", "data"),
    State("store-gp-view-mode", "data"),
    prevent_initial_call="initial_duplicate",
)
def restore_gp_folding_controls(user_tab_id, stored_view_mode):
    """Refills P / Epoch from transport meta and Mag/Flux from session chrome.

    Args:
        user_tab_id (str, optional): Browser tab id from session storage.
        stored_view_mode (str, optional): Last Mag/Flux radio value.

    Returns:
        tuple: Period, display epoch, and view-mode radio value.

    Raises:
        PreventUpdate: When there is no tab id or no cached light curve.
    """
    lc_json_string = _read_gp_transport_json(user_tab_id)
    if not lc_json_string:
        raise PreventUpdate
    try:
        period, epoch_abs, active_domain = folding_metadata_from_transport(
            lc_json_string
        )
    except Exception as exc:
        logger.warning("GP restore folding controls failed: %s", exc)
        raise PreventUpdate from exc
    epoch_display = (
        display_epoch_offset(epoch_abs, jd0) if epoch_abs is not None else None
    )
    if stored_view_mode in ("mag", "flux"):
        view_mode = stored_view_mode
    else:
        view_mode = active_domain if active_domain in ("mag", "flux") else "mag"
    logger.info("GP restored folding controls from transport meta.")
    return period, epoch_display, view_mode


@callback(
    Output("store-gp-lc-revision", "data", allow_duplicate=True),
    Input("input-period", "value"),
    Input("input-epoch", "value"),
    State("store-gp-user-tab-id", "data"),
    prevent_initial_call=True,
)
def sync_gp_ephemeris_to_cache(period, epoch, user_tab_id):
    """Writes prep period and epoch through to transport ``meta``.

    Remount restore reads these fields from the session cache, so typed values
    must not live only in the form widgets. Mag/Flux stays in
    ``store-gp-view-mode`` so native ``active_domain`` is not overwritten.

    Args:
        period: Sidebar period in days, or empty.
        epoch: Sidebar epoch as display MJD, or empty.
        user_tab_id: Session cache key.

    Returns:
        Any: ``dash.no_update`` (cache write only).

    Raises:
        PreventUpdate: When there is no cache or values are unchanged.
    """
    lc_json_string = _read_gp_transport_json(user_tab_id)
    if not lc_json_string:
        raise PreventUpdate
    try:
        updated, changed = apply_folding_metadata_to_transport(
            lc_json_string,
            period,
            epoch,
            display_epoch=jd0,
        )
        if not changed:
            raise PreventUpdate
        _write_gp_transport_json(user_tab_id, updated)
        logger.debug(
            "GP wrote ephemeris to session cache (P=%s, epoch=%s)",
            period,
            epoch,
        )
        return no_update
    except PreventUpdate:
        raise
    except Exception as exc:
        logger.warning("GP ephemeris write-through failed: %s", exc)
        raise PreventUpdate from exc


@callback(
    Output("store-gp-view-mode", "data", allow_duplicate=True),
    Input("view-mode-radio", "value"),
    State("store-gp-user-tab-id", "data"),
    prevent_initial_call=True,
)
def snapshot_gp_view_mode(view_mode, user_tab_id):
    """Persists the Mag/Flux prep radio in session storage.

    Args:
        view_mode: ``mag`` or ``flux``.
        user_tab_id: Session cache key.

    Returns:
        str: View mode to store.

    Raises:
        PreventUpdate: When no curve is loaded or the value is empty.
    """
    if not user_tab_id or view_mode not in ("mag", "flux"):
        raise PreventUpdate
    if not has_cached_lc(GP_PAGE_NAMESPACE, user_tab_id):
        raise PreventUpdate
    return view_mode


@callback(
    Output("store-gp-prep-switches", "data"),
    Input("gp-prep-show-registry", "value"),
    Input("gp-prep-show-errorbars", "value"),
    prevent_initial_call=True,
)
def snapshot_gp_prep_switches(show_registry, show_errorbars):
    """Persists prep registry / error-bar switches in session storage.

    Args:
        show_registry: Selected intervals registry switch.
        show_errorbars: Error-bar switch.

    Returns:
        dict: ``{"show_registry": bool, "show_errorbars": bool}``.
    """
    return {
        "show_registry": bool(show_registry),
        "show_errorbars": bool(show_errorbars),
    }


@callback(
    Output("gp-prep-show-registry", "value", allow_duplicate=True),
    Output("gp-prep-show-errorbars", "value", allow_duplicate=True),
    Input("store-gp-prep-switches", "data"),
    prevent_initial_call="initial_duplicate",
)
def restore_gp_prep_switches(stored):
    """Refills the prep display switches from session storage.

    Args:
        stored (dict, optional): ``store-gp-prep-switches`` payload.

    Returns:
        tuple: Show-registry and show-errorbars values.

    Raises:
        PreventUpdate: When the store is empty.
    """
    if not isinstance(stored, dict) or not stored:
        raise PreventUpdate
    show_registry, show_errorbars = _prep_display_switch_flags(stored)
    if (
        stored.get("show_registry") is None
        and stored.get("show_intervals") is None
        and stored.get("show_errorbars") is None
    ):
        raise PreventUpdate
    logger.info("GP restored prep display switches from session store.")
    return show_registry, show_errorbars


# Callbacks for Intervals file upload/download/signs

# Immediate busy chip while the sync ingest callback runs (Ticket 6 Option B).
register_upload_busy_clientside("upload-lc")
register_upload_busy_clientside("upload-intervals")
register_upload_busy_clientside("upload-oc-toms")


@callback(
    Output("upload-intervals-text", "children"),
    Input("store-active-intervals-name", "data"),
)
def update_global_intervals_label(stored_status):
    """Renders the intervals file name chip from the shared status store.

    Args:
        stored_status (dict | None): ``{"name": str, "tone": str}`` written by the
            interval upload and download callbacks.

    Returns:
        dash development component: Placeholder when no file is active, otherwise
        the file name chip.
    """
    if not stored_status:
        return upload_placeholder()

    return _gp_upload_status(stored_status["name"], tone=stored_status["tone"])


@callback(
    # region unfold me
    Output("store-intervals-data", "data"),
    Output("store-active-intervals-name", "data"),
    Output(upload_detail_id("intervals"), "children"),
    Output("main-workflow-accordion", "active_item", allow_duplicate=True),
    Input("upload-intervals", "contents"),
    State("upload-intervals", "filename"),
    State("main-workflow-accordion", "active_item"),
    prevent_initial_call=True,
    # endregion
)
def upload_intervals(contents, filename, accordion_active):
    """Ingests an intervals file and opens Lightcurve and intervals on success.

    Args:
        contents: ``dcc.Upload`` file payload.
        filename: Original upload filename.
        accordion_active: Current workflow accordion ``active_item``.

    Returns:
        tuple: Intervals store, file-name chip, detail slot, and accordion open
        set. Failures leave the accordion unchanged.
    """
    if contents is None:
        return dash.no_update, dash.no_update, dash.no_update, dash.no_update
    try:
        content_type, content_string = contents.split(",")
        decoded = base64.b64decode(content_string)
        # Convert bytes -> text -> StringIO
        text = decoded.decode(
            "utf-8", errors="ignore"
        )  # "ignore"  to prevent the whole app
        # from crashing over a single non-ASCII character.
        intervals_list = load_intervals(io.StringIO(text))
        return (
            intervals_list,
            {"name": filename, "tone": "ok"},
            None,
            _active_items_opening_lc(accordion_active),
        )
        # --- Success UI ---
        # return intervals_list, filename
        # return intervals_list, html.Div([
        #     html.I(className="bi bi-check-circle-fill me-2", style={"color": "#28a745"}),
        #     html.B(filename)
        # ])
    except Exception as e:
        # 1. Log full traceback for terminal
        logging.error(f"Error processing interval file {filename}:")
        logging.error(traceback.format_exc())

        return (
            dash.no_update,
            {"name": filename, "tone": "error"},
            upload_failure_detail(
                "Intervals upload failed",
                format_user_upload_error(e),
            ),
            dash.no_update,
        )
        # return dash.no_update, html.Div([
        #     html.I(className="bi bi-exclamation-octagon-fill me-2", style={"color": "#dc3545"}),
        #     html.Span(
        #         [html.B("Error: "), filename],
        #         id=safe_id,
        #         style={"color": "#dc3545", "fontSize": "0.85rem", "cursor": "help"}
        #     ),
        #     dbc.Tooltip(
        #         f"Interval Load Error: {str(e)}",
        #         target=safe_id,
        #         placement="right",
        #         style={"fontSize": "0.75rem"}
        #     )
        # ])

    # content_type, content_string = contents.split(',')
    # decoded = base64.b64decode(content_string)
    #
    # # convert bytes -> text -> StringIO
    # text = decoded.decode('utf-8')
    # intervals_list = load_intervals(io.StringIO(text))
    # return intervals_list


@callback(
    # region infold
    Output("download-intervals-file", "data"),
    Output("store-active-intervals-name", "data", allow_duplicate=True),
    Output(
        upload_detail_id("intervals"),
        "children",
        allow_duplicate=True,
    ),
    Input("btn-download-intervals", "n_clicks"),
    State("store-intervals-data", "data"),
    State("export-intervals-filename", "value"),
    prevent_initial_call=True,
    # endregion
)
def download_intervals(n_clicks, intervals, custom_name):
    if not n_clicks or not intervals:
        return dash.no_update, dash.no_update, dash.no_update

    content = format_intervals_download(intervals)
    export_name = intervals_export_download_name(custom_name)

    return (
        dict(content=content, filename=export_name),
        {"name": export_name, "tone": "info"},
        None,
    )
    # return dict(content=content, filename=export_name), export_name


@callback(
    # region unfold
    Output("store-intervals-data", "data", allow_duplicate=True),
    Input("btn-clear-intervals", "n_clicks"),
    prevent_initial_call=True,
    # endregion
)
def clear_all_intervals(n_clicks):
    if n_clicks:
        return []  # Return empty list to the store
    return dash.no_update


@callback(
    # region unfold
    Output(
        {"type": "float-input", "index": "length_scale_min"},
        "value",
        allow_duplicate=True,
    ),
    Output(
        {"type": "float-input", "index": "length_scale_init"},
        "value",
        allow_duplicate=True,
    ),
    Output(
        {"type": "float-input", "index": "length_scale_max"},
        "value",
        allow_duplicate=True,
    ),
    Input("scale-calc-trigger", "data"),
    State("store-intervals-data", "data"),
    State("store-gp-user-tab-id", "data"),
    prevent_initial_call=True,
    # endregion
)
def update_GP_scale(trigger_clicks, intervals, user_tab_id):
    """Fills length-scale bounds from data when the user clicks Guess parameters."""
    lc_json_string = _read_gp_transport_json(user_tab_id)
    if not trigger_clicks or not lc_json_string or not intervals:
        return dash.no_update, dash.no_update, dash.no_update

    # di = json.loads(lc_json_string)
    # df_lc = pd.DataFrame(data=di['data'], columns=di['columns'])

    # Search for the first interval that actually contains enough data points
    try:
        lc_arrays = decode_gp_flux_arrays(lc_json_string)
    except (ValueError, PipeException):
        logger.warning("GP length-scale guess skipped: calibration cannot convert")
        return dash.no_update, dash.no_update, dash.no_update
    for piece in intervals:
        jd_min, jd_max = piece[0], piece[1]
        frag = slice_gp_flux_arrays(lc_arrays, jd_min, jd_max)

        if len(frag) >= LEN_MIN:
            scale = guess_length_scale(frag)
            return (
                round(
                    scale["length_scale_min"], 6
                ),  # round here is purely for UI aesthetics
                round(scale["length_scale_init"], 6),
                round(scale["length_scale_max"], 6),
            )
    return dash.no_update, dash.no_update, dash.no_update


@callback(
    # region unfold
    Output("store-intervals-data", "data", allow_duplicate=True),
    Output("folding-switch", "value"),
    Output("gp-interval-add-feedback", "children"),
    Input("btn-add-interval", "n_clicks"),
    State("prep-graph", "selectedData"),
    State("store-intervals-data", "data"),
    State("folding-switch", "value"),  # we handle selection on a folded curve
    State("input-period", "value"),  # we bring phase interval into jd-space
    State("input-epoch", "value"),
    State("gp_time_axis_switch", "value"),
    State("store-gp-user-tab-id", "data"),
    State("store-gp-prep-working-window", "data"),
    State("gp-fold-ephemeris-mode", "value"),
    State("input-oc-a", "value"),
    State("input-oc-b", "value"),
    State("input-oc-c", "value"),
    State("gp-prep-trend-mode", "value"),
    prevent_initial_call=True,
    # endregion
)
def add_selection_to_registry(
    n_clicks,
    selected_data,
    current_intervals,
    folding_on,
    period,
    epoch,
    time_axis_mode,
    user_tab_id,
    working_window_store,
    fold_ephemeris_mode,
    oc_a,
    oc_b,
    oc_c,
    trend_mode_on,
):
    if not n_clicks or not selected_data or "range" not in selected_data:
        return dash.no_update, dash.no_update, dash.no_update

    if gp_checklist_switch_is_on(trend_mode_on):
        return (
            dash.no_update,
            dash.no_update,
            status_alert(
                "Turn off Remove trend before adding intervals from a box selection.",
                "warning",
            ),
        )

    lc_json = _read_gp_transport_json(user_tab_id)
    x_min, x_max = selected_data["range"]["x"]
    updated_list = list(current_intervals or [])

    try:
        if folding_on:
            if not period or period <= 0:
                raise PipeException(
                    "Set a valid period before adding intervals on the folded curve."
                )
            if not lc_json:
                raise PipeException("Upload a light curve before adding intervals.")

            phi_lo, phi_hi = validate_extended_phase_selection(x_min, x_max)
            epoch_abs = absolute_jd_from_display_epoch(epoch, jd0)
            obs_bounds = observation_jd_bounds_tuple(
                normalize_working_window(working_window_store)
            )
            fold_mode = fold_ephemeris_mode or FOLD_EPHEMERIS_CONSTANT
            if fold_mode == FOLD_EPHEMERIS_QUADRATIC_OC:
                new_intervals = get_intervals_from_phase_quadratic(
                    lc_json,
                    phi_lo,
                    phi_hi,
                    period,
                    epoch_abs,
                    gp_parse_oc_coefficient(oc_a),
                    gp_parse_oc_coefficient(oc_b),
                    gp_parse_oc_coefficient(oc_c),
                    observation_jd_bounds=obs_bounds,
                )
            else:
                new_intervals = get_intervals_from_phase(
                    lc_json,
                    phi_lo,
                    phi_hi,
                    period,
                    epoch_abs,
                    observation_jd_bounds=obs_bounds,
                )
            if not new_intervals:
                raise PipeException(
                    "No intervals fall inside the working time range for this phase selection."
                )
            assert_phase_intervals_not_duplicates(new_intervals, updated_list)
            updated_list.extend(new_intervals)
        else:
            mode = time_axis_mode or TIME_AXIS_MJD
            left_jd = plot_x_to_jd(x_min, mode, jd0)
            right_jd = plot_x_to_jd(x_max, mode, jd0)
            new_interval = [round(left_jd, 6), round(right_jd, 6)]
            assert_phase_intervals_not_duplicates([new_interval], updated_list)
            updated_list.append(new_interval)

        updated_list.sort(key=lambda x: x[0])
        fold_out = [] if gp_checklist_switch_is_on(folding_on) else dash.no_update
        return updated_list, fold_out, None

    except PipeException as exc:
        return (
            dash.no_update,
            dash.no_update,
            status_alert(str(exc), "warning"),
        )


# @callback(
#     # region infold
#     Output('store-intervals-data', 'data', allow_duplicate=True),
#     Input('btn-add-interval', 'n_clicks'),
#     State('prep-graph', 'selectedData'),
#     State('store-intervals-data', 'data'),
#     State('folding-switch', 'value'),  # We need to know if we are in Phase or JD!
#     prevent_initial_call=True
#     # endregion
# )
# def add_selection_to_registry_back(n_clicks, selected_data, current_intervals, folding_on):
#     if not n_clicks or not selected_data:
#         return dash.no_update
#
#     # 1. Extract the X-range from the selection
#     # SelectedData contains 'range': {'x': [min, max]}
#     if 'range' in selected_data:
#         x_min, x_max = selected_data['range']['x']
#
#         # BETA-TESTER WARNING:
#         # If folding is ON, x_min/max are PHASES (0-1).
#         # If folding is OFF, they are JD.
#         # For now, let's assume the user selects in JD (unfolded) mode.
#         if folding_on:
#             # We might want to warn the user or handle phase-to-jd conversion later
#             return dash.no_update
#
#             # 2. Append to our list
#         new_interval = [round(x_min, 6), round(x_max, 6)]
#
#         # current_intervals is usually a list of lists: [[start1, end1], [start2, end2]]
#         updated_list = current_intervals if current_intervals else []
#
#         # Prevent exact duplicates
#         if new_interval not in updated_list:
#             updated_list.append(new_interval)
#             # Sort by JD start time
#             updated_list.sort(key=lambda x: x[0])
#
#         return updated_list
#
#     return dash.no_update


# ------- interval registry stuff ----
def _build_interval_registry_children(
    intervals,
    time_axis_mode,
    working_window_store,
    user_tab_id,
):
    """Builds Selected intervals cards (or an empty-state message).

    Args:
        intervals: Interval registry rows.
        time_axis_mode: Prep time-axis mode.
        working_window_store: Working-range store payload.
        user_tab_id: Session cache key for timescale metadata.

    Returns:
        list or component: Registry body children.
    """
    if not intervals:
        return html.P("No intervals selected.", className="text-muted small italic")

    axis_mode = time_axis_mode or TIME_AXIS_MJD
    timescale = None
    lc_json_string = _read_gp_transport_json(user_tab_id)
    if lc_json_string:
        try:
            import json as _json

            meta = _json.loads(lc_json_string).get("meta") or {}
            timescale = meta.get("timescale")
        except (TypeError, ValueError, _json.JSONDecodeError):
            timescale = None

    working_window = normalize_working_window(working_window_store)
    labels = format_interval_display_pairs(
        intervals,
        time_axis_mode=axis_mode,
        display_epoch=jd0,
        timescale=timescale,
    )
    cards = []
    for i, interval in enumerate(intervals):
        start_label, end_label = labels[i]
        outside = working_window is not None and not interval_overlaps_jd_window(
            interval,
            working_window["jd_min"],
            working_window["jd_max"],
        )
        row_class = "gp-registry-item"
        if outside:
            row_class = "gp-registry-item gp-registry-item-outside"
        cards.append(
            dbc.Card(
                [
                    dbc.CardBody(
                        [
                            html.Div(
                                [
                                    html.Div(
                                        [
                                            html.B(start_label),
                                            html.Span(" - "),
                                            html.B(end_label),
                                        ],
                                        className="small gp-registry-item-values",
                                    ),
                                    dbc.Button(
                                        html.I(className="bi bi-trash"),
                                        id={"type": "del-int", "index": i},
                                        color="link",
                                        size="sm",
                                        className="gp-registry-action text-danger",
                                        title="Delete",
                                    ),
                                ],
                                className=row_class,
                            )
                        ]
                    )
                ],
                className="shadow-sm",
            )
        )
    return cards


@callback(
    Output("registry-list-container", "children"),
    Output("registry-collapse", "is_open"),
    Output("registry-toggle-icon", "className"),
    Input("store-intervals-data", "data"),
    Input("gp_time_axis_switch", "value"),
    Input("store-gp-prep-working-window", "data"),
    Input("store-gp-prep-switches", "data"),
    Input("btn-toggle-registry", "n_clicks"),
    State("store-gp-user-tab-id", "data"),
    State("registry-collapse", "is_open"),
)
def render_registry(
    intervals,
    time_axis_mode,
    working_window_store,
    prep_switches,
    _n_clicks,
    user_tab_id,
    is_open,
):
    """Builds registry cards and opens the panel only when content is ready.

    Turning Show intervals registry on waits for the card list, then opens the
    collapse in the same response so the empty shell never flashes. The chevron
    only toggles visibility and keeps existing children mounted.

    Args:
        intervals: Interval registry rows.
        time_axis_mode: Prep time-axis mode.
        working_window_store: Working-range store payload.
        prep_switches: ``store-gp-prep-switches`` payload.
        _n_clicks: Registry chevron clicks.
        user_tab_id: Session cache key for timescale metadata.
        is_open (bool): Current collapse state.

    Returns:
        tuple: ``(children, is_open, icon_class_name)``.

    Raises:
        PreventUpdate: Chevron click while the registry switch is off.
    """
    show_registry, _ = _prep_display_switch_flags(prep_switches)
    triggered = callback_context.triggered_id

    if not show_registry:
        if triggered == "btn-toggle-registry":
            raise PreventUpdate
        return (
            html.P(
                "Turn on Show intervals registry to list registered windows.",
                className="text-muted small italic",
            ),
            False,
            "bi bi-chevron-left",
        )

    if triggered == "btn-toggle-registry":
        if is_open:
            return no_update, False, "bi bi-chevron-left"
        return no_update, True, "bi bi-chevron-right"

    body = _build_interval_registry_children(
        intervals,
        time_axis_mode,
        working_window_store,
        user_tab_id,
    )
    # Content and open state travel together (switch on, remount, data refresh).
    return body, True, "bi bi-chevron-right"


# --------  Delete individual interval ----------
@callback(
    # region unfold
    Output("store-intervals-data", "data", allow_duplicate=True),
    Input({"type": "del-int", "index": ALL}, "n_clicks"),
    State("store-intervals-data", "data"),
    prevent_initial_call=True,
    # endregion
)
def delete_interval(n_clicks_list, current_intervals):
    # Check if any button was actually clicked
    if not any(n_clicks_list):
        return dash.no_update

    # Find which button index was triggered
    ctx = dash.callback_context
    if not ctx.triggered:
        return dash.no_update

    # Extract the index from the triggered ID string
    # e.g., '{"index":2,"type":"del-int"}.n_clicks' -> 2
    import json

    triggered_id = json.loads(ctx.triggered[0]["prop_id"].split(".")[0])
    idx_to_remove = triggered_id["index"]

    # Remove the item and return the new list
    if current_intervals and idx_to_remove < len(current_intervals):
        new_list = [
            item for i, item in enumerate(current_intervals) if i != idx_to_remove
        ]
        return new_list

    return dash.no_update


# ================= GP callbacks ===================


@callback(
    Input("stop-btn", "n_clicks"),
    prevent_initial_call=True,
)
def gp_request_batch_stop(_n_clicks):
    """Cooperative stop: finish the current fit, then exit the batch loop."""
    request_gp_batch_stop()


@callback(
    # region unfold
    Output("gp-header-area", "children"),
    Input("run-btn", "n_clicks"),  # User clicks Run
    Input("stop-btn", "n_clicks"),
    Input("finished-signal", "children"),  # The Monster finishes
    prevent_initial_call=True,
    # endregion
)
def update_gp_status_ui(run_clicks, stop_clicks, signal_status):
    ctx = dash.callback_context
    if not ctx.triggered:
        return dash.no_update

    trigger_id = ctx.triggered[0]["prop_id"].split(".")[0]

    # 1. THE START: User clicks Run
    if trigger_id == "run-btn" and run_clicks > 0:
        return html.Div(
            [
                html.H6("GP processing view", className="gp-card-title"),
                dbc.Badge(
                    [
                        html.I(className="bi bi-hourglass-split me-2"),
                        "RUNNING - Modeling...",
                    ],
                    color="warning",
                    className="ms-2",
                ),
            ],
            className="d-flex align-items-center mb-3",
        )

    # 2. User clicks Stop (current fit finishes, then review partial results)
    if trigger_id == "stop-btn" and stop_clicks > 0:
        return html.Div(
            [
                html.H6("GP processing view", className="gp-card-title"),
                dbc.Badge(
                    [
                        html.I(className="bi bi-pause-circle me-2"),
                        "STOPPING - finishing current fit…",
                    ],
                    color="warning",
                    className="ms-2",
                ),
            ],
            className="d-flex align-items-center mb-3",
        )

    # 3. THE INTERMEDIATE: Plotting has started but isn't over
    if trigger_id == "finished-signal" and signal_status == "WAITING":
        return html.Div(
            [
                html.H6("GP processing view", className="gp-card-title"),
                dbc.Badge(
                    [
                        html.I(className="bi bi-gear-wide-connected me-2"),
                        "GENERATING PLOTS...",
                    ],
                    color="info",
                    className="ms-2",
                ),
            ],
            className="d-flex align-items-center mb-3",
        )

    # 4. THE END: Only show the "Finished" badge for the explicit final signal
    if trigger_id == "finished-signal" and signal_status in (
        "FINISHED",
        "FINISHED_STOPPED",
    ):
        stopped = signal_status == "FINISHED_STOPPED"
        badge_text = "STOPPED - review completed fits" if stopped else "FINISHED"
        badge_color = "warning" if stopped else "success"
        return html.Div(
            [
                html.H6("Results: Normalised flux vs JD", className="gp-card-title"),
                dbc.Badge(
                    [html.I(className="bi bi-check-all me-2"), badge_text],
                    color=badge_color,
                    className="ms-2",
                ),
            ],
            className="d-flex align-items-center mb-3",
        )

    return dash.no_update


def create_interval_card(content, badges=None, is_fail=False, checkbox_id=None):
    """
    Wraps a graph or an alert into a standardized card with badges and checkboxes.
    """
    badge_row = html.Div(badges, className="gp-review-badges") if badges else None

    # Checkbox logic for Review Mode
    checkbox = None
    if checkbox_id:
        checkbox = dbc.Checkbox(
            id=checkbox_id,
            value=not is_fail,
            disabled=is_fail,  # Can't keep a failure
            label="Keep result" if not is_fail else "Fit failed",
            className="mb-1 fw-bold",
        )

    return dbc.Col(
        html.Div(
            [checkbox, badge_row, content],
            className=(
                "gp-review-card gp-review-card-fail" if is_fail else "gp-review-card"
            ),
        ),
        width=CARD_COL_WIDTH,
        className="px-1 mb-2",
    )


@callback(
    # region unfold me
    Output("graphs-container", "children", allow_duplicate=True),
    Output("finished-signal", "children", allow_duplicate=True),  # Final signal
    Output("store-results-data", "data"),  # Export metadata and include flags
    Output("gp-review-page-label", "children"),
    Output("oc-export-filename", "value", allow_duplicate=True),
    Input("run-btn", "n_clicks"),
    State("store-gp-user-tab-id", "data"),
    State("store-intervals-data", "data"),
    State("guess-sigma", "value"),
    State("extrema-mode", "value"),
    State("kernel-type", "value"),
    State({"type": "float-input", "index": ALL}, "id"),  # Get the IDs
    State({"type": "float-input", "index": ALL}, "value"),  # Get the values
    State("gp-max-half-width", "value"),
    State("store-gp-lc-filename", "data"),
    State("upload-lc", "filename"),
    State("oc-tom-source", "value"),
    background=True,
    running=[
        (Output("run-btn", "disabled"), True, False),
        (Output("stop-btn", "disabled"), False, True),
    ],
    progress=[
        Output("gp-live-progress-label", "children"),
        *_LIVE_SLOT_PROGRESS_OUTPUTS,
        Output("finished-signal", "children"),
    ],
    # this is why we place set_progress between input arguments
    prevent_initial_call=True,
    # endregion
)
def run_gp(
    set_progress,
    n_clicks,
    user_tab_id,
    intervals,
    guess_sigma,
    extrema_mode,
    kernel_type,
    ids,
    float_values,
    max_half_width_raw,
    stored_lc_name,
    upload_filename,
    oc_source,
):
    def _push_live(stored_entries: list, total_work: int) -> None:
        done = len(stored_entries)
        visible_page = live_visible_page_for_done_count(done)
        slots = build_live_page_slot_children(stored_entries, visible_page)
        label = live_progress_label(done, total_work)
        set_progress((label, *slots, "WAITING"))

    empty_slots = build_live_page_slot_children([], 0)
    set_progress((live_progress_label(0, 0), *empty_slots, "WAITING"))
    clear_gp_batch_stop()
    logger.debug("run_gp started")
    lc_filename = _session_lc_filename(stored_lc_name, upload_filename)
    lc_json_string = _read_gp_transport_json(user_tab_id)
    try:
        p = build_gp_float_params(ids, float_values)
    except ValueError as exc:
        error_alert = status_alert(str(exc), "warning")
        return error_alert, "FINISHED", None, "", no_update
    try:
        max_half_width_d = resolve_max_half_width_d(max_half_width_raw)
    except ValueError as exc:
        error_alert = status_alert(str(exc), "warning")
        return error_alert, "FINISHED", None, "", no_update
    # Add a standalone guess_sigma
    p["guess_sigma"] = guess_sigma
    p["extrema_mode"] = extrema_mode
    p["kernel_type"] = kernel_type
    logger.debug("GP params: %s", p)

    # 1. Validation: Ensure files are loaded
    if not lc_json_string or not intervals:
        error_alert = status_alert(
            "Please upload both lightcurve and intervals files.", "warning"
        )
        return error_alert, "FINISHED", None, "", no_update
        # return status_alert("Please upload both lightcurve and intervals files.", "warning")
    # di = json.loads(lc_json_string)
    # df_lc = pd.DataFrame(data=di['data'], columns=di['columns'])

    # Decode the light curve once, then slice per interval: decoding is the
    # expensive half and does not depend on the interval.
    try:
        lc_arrays = decode_gp_flux_arrays(lc_json_string)
    except (ValueError, PipeException) as exc:
        error_alert = status_alert(str(exc), "warning")
        return error_alert, "FINISHED", None, "", no_update
    work_items = []
    for piece in intervals:
        jd_min, jd_max = piece[0], piece[1]
        lo, hi, capped = apply_half_width_cap(jd_min, jd_max, max_half_width_d)
        frag = slice_gp_flux_arrays(lc_arrays, lo, hi)
        work_items.append((lo, hi, frag, capped))

    total_work = len(work_items)
    _push_live([], total_work)

    stored_entries: list[dict] = []
    stopped_early = False

    for jd_min, jd_max, frag, capped in work_items:
        if gp_batch_stop_requested():
            stopped_early = True
            logger.info(
                "GP batch stopped before extremum (%s done)", len(stored_entries)
            )
            break

        logger.debug("GP interval points: %s (capped=%s)", len(frag), capped)

        res_entry = {"jd_min": jd_min, "jd_max": jd_max, "is_fail": False}
        fig = None

        if len(frag) < LEN_MIN:
            res_entry.update(
                {
                    "is_fail": True,
                    "error": f"Need at least {LEN_MIN} points, got {len(frag)}",
                    "badge_specs": [{"label": "FAILED", "color": "danger"}],
                }
            )
            fig = figure_from_gp_observations(
                frag["jd"].to_numpy(),
                frag["flux"].to_numpy(),
                display_epoch=jd0,
            )
        else:
            try:
                gp_res = gp_peak_pipeline(frag, params=p)
                fig = figure_from_gp_result(gp_res, display_epoch=jd0)

                # Extract kernel params for badges
                # optimized_params = gp_res['gp'].kernel_.get_params()
                k_obj = gp_res["gp"].kernel_
                # k1 is ConstantKernel, k2 is Matern/RBF
                opt_ampl = k_obj.k1.constant_value
                opt_l = k_obj.k2.length_scale

                # opt_l = optimized_params.get('k1__k2__length_scale', 0.0)
                # opt_w = optimized_params.get('k2__noise_level', 0.0)

                # Colour logic for Length Scale
                if opt_l <= p["length_scale_min"] * 1.01:
                    l_color = "indigo"  # too short
                elif opt_l >= p["length_scale_max"] * 0.99:
                    l_color = "danger"  # red, too long
                else:
                    l_color = "success"

                # Amplitude badge (Replaces White Noise)
                # If amplitude hits the "Goldilocks" bounds,
                # maybe colour it yellow to warn the user
                amp_color = "info" if (0.01 < opt_ampl < 10.0) else "warning"

                badge_specs = success_badge_specs(
                    kernel_type,
                    opt_l,
                    l_color,
                    opt_ampl,
                    amp_color,
                    gp_res["jd_peak_std"],
                    window_capped=capped,
                )

                res_entry.update(
                    {
                        "jd_peak": gp_res["jd_peak"],
                        "jd_peak_std": gp_res["jd_peak_std"],
                        "badge_specs": badge_specs,
                        "kernel_type": kernel_type,
                        "length_scale": float(opt_l),
                        "amplitude": float(opt_ampl),
                        "scale_limit_flag": scale_limit_flag(
                            float(opt_l),
                            float(p["length_scale_min"]),
                            float(p["length_scale_max"]),
                        ),
                    }
                )

            except Exception as e:
                res_entry.update(
                    {
                        "is_fail": True,
                        "error": str(e),
                        "badge_specs": [{"label": "FAILED", "color": "danger"}],
                    }
                )
                fig = figure_from_gp_observations(
                    frag["jd"].to_numpy(),
                    frag["flux"].to_numpy(),
                    display_epoch=jd0,
                )

        figure_json = fig.to_plotly_json() if fig is not None else None
        if figure_json is None and not res_entry["is_fail"]:
            res_entry["is_fail"] = True
            res_entry["error"] = "Missing plot for a successful GP fit"
            res_entry["badge_specs"] = [{"label": "FAILED", "color": "danger"}]
        stored_entries.append(
            serialise_review_entry(res_entry, figure_json=figure_json)
        )
        _push_live(stored_entries, total_work)

        if gp_batch_stop_requested():
            stopped_early = True
            logger.info("GP batch stopped after %s fits", len(stored_entries))
            break

    if not stored_entries:
        msg = (
            "No fits completed before stop." if stopped_early else "No fits to review."
        )
        return (
            status_alert(msg, "warning"),
            "FINISHED_STOPPED" if stopped_early else "FINISHED",
            None,
            "",
            no_update,
        )

    # --- FINAL PHASE (Review): one page of cards; full list on server cache ---
    run_id = uuid.uuid4().hex
    save_gp_review_run(run_id, stored_entries)
    store_payload = build_review_store_payload(
        run_id,
        stored_entries,
        stopped_early=stopped_early,
        source_filename=lc_filename,
        max_half_width_d=max_half_width_d,
    )
    page_children = render_review_page(stored_entries, 0, store_payload["include"])
    page_label = review_page_label(0, len(stored_entries))

    finish_signal = "FINISHED_STOPPED" if stopped_early else "FINISHED"
    oc_name = no_update
    if (oc_source or "gp") == "gp":
        oc_name = oc_default_export_stem_for_source("gp", gp_store=store_payload)
    return page_children, finish_signal, store_payload, page_label, oc_name


@callback(
    # region unfold me
    Output({"type": "float-input", "index": ALL}, "value"),
    Output("guess-sigma", "value"),
    Output("kernel-type", "value"),
    Output("scale-calc-trigger", "data"),  # Trigger scale recalculation
    Input("reset-btn", "n_clicks"),
    State({"type": "float-input", "index": ALL}, "id"),
    State("scale-calc-trigger", "data"),
    prevent_initial_call=True,
    # endregion
)
def guess_gp_parameters(n_clicks, ids, current_trigger):
    """Applies default amplitude/noise guesses and data-driven length-scale bounds."""
    if not n_clicks:
        return dash.no_update, dash.no_update, dash.no_update, dash.no_update

    float_resets = [str(params_float[val_id["index"]]) for val_id in ids]
    return float_resets, GUESS_SIGMA, KERNEL_TYPE, current_trigger + 1


# ---- Download results logic


@callback(
    Output("export-intervals-filename", "value"),
    Input("store-active-intervals-name", "data"),
    Input("store-gp-lc-filename", "data"),
    Input("upload-intervals", "filename"),
    Input("upload-lc", "filename"),
    prevent_initial_call="initial_duplicate",
)
def update_intervals_output_filename(
    intervals_status, lc_stored_name, intervals_filename, lc_filename
):
    """Default interval export stem: ``{name}_int`` from intervals or light curve.

    Args:
        intervals_status: Session intervals chip payload.
        lc_stored_name: Session light-curve filename.
        intervals_filename: Live intervals upload filename, if any.
        lc_filename: Live light-curve upload filename, if any.

    Returns:
        str: Stem that always ends with ``_int`` before the download adds ``.dat``.
    """
    source = _session_intervals_filename(
        intervals_status, intervals_filename
    ) or _session_lc_filename(lc_stored_name, lc_filename)
    return gp_suggested_intervals_stem(source)


@callback(
    Output("export-lc-filename", "value"),
    Input("store-gp-lc-filename", "data"),
    Input("upload-lc", "filename"),
    prevent_initial_call="initial_duplicate",
)
def update_lc_export_default_filename(stored_name, upload_filename):
    """Default light curve export stem from the uploaded file name."""
    filename = _session_lc_filename(stored_name, upload_filename)
    if filename:
        return suggested_lc_export_stem(filename)
    return "gp_lightcurve"


@callback(
    Output("btn-download-lc", "disabled"),
    Input("store-gp-lc-revision", "data"),
    Input("store-gp-user-tab-id", "data"),
)
def gate_lc_export_button(_revision, user_tab_id):
    """Light curve export is available whenever prep data is cached."""
    return not (user_tab_id and has_cached_lc(GP_PAGE_NAMESPACE, user_tab_id))


@callback(
    Output("download-lc-file", "data"),
    Output("gp-lc-export-feedback", "children"),
    Input("btn-download-lc", "n_clicks"),
    State("store-gp-user-tab-id", "data"),
    State("gp-lc-export-format", "value"),
    State("export-lc-filename", "value"),
    State("store-gp-lc-filename", "data"),
    State("upload-lc", "filename"),
    State("store-gp-prep-working-window", "data"),
    State("input-period", "value"),
    State("input-epoch", "value"),
    prevent_initial_call=True,
)
def download_gp_prep_lightcurve(
    n_clicks,
    user_tab_id,
    table_format,
    filename_stem,
    stored_lc_name,
    upload_filename,
    working_window_store,
    period,
    epoch,
):
    """Exports the cached prep light curve (including manual detrend) via lc_bridge."""
    lc_json_string = _read_gp_transport_json(user_tab_id)
    if not n_clicks or not lc_json_string:
        raise PreventUpdate
    fmt = table_format or DEFAULT_EXPORT_FORMAT
    upload_filename = _session_lc_filename(stored_lc_name, upload_filename)
    try:
        export_json = transport_json_for_prep_export(
            lc_json_string,
            working_window_store,
        )
        lcd = curvedash_from_transport_json(
            export_json,
            source_name=upload_filename,
        )
        apply_export_ephemeris(
            lcd,
            period,
            epoch,
            display_epoch=jd0,
        )
        file_bytes = export_curvedash(lcd, fmt)
        outfile = lc_export_download_name(filename_stem, fmt)
        return dcc.send_bytes(file_bytes, outfile), None
    except PipeException as exc:
        logger.warning("GP light curve export failed: %s", exc)
        return no_update, status_alert(str(exc), "warning")
    except Exception as exc:
        logger.exception("GP light curve export failed")
        return no_update, status_alert(f"Could not export light curve: {exc}", "danger")


# Build GP output filename
@callback(
    Output("export-filename", "value"),
    Input("store-gp-lc-filename", "data"),
    Input("upload-lc", "filename"),
    prevent_initial_call="initial_duplicate",
)
def update_default_filename(stored_name, upload_filename):
    """Default GP timing export stem: ``{lightcurve}_gp``."""
    return gp_suggested_timing_stem(_session_lc_filename(stored_name, upload_filename))


@callback(
    # region unfold me
    Output("download-results", "data"),
    Input("save-file-btn", "n_clicks"),
    State("export-filename", "value"),
    State("store-results-data", "data"),
    State("extrema-mode", "value"),
    prevent_initial_call=True,
    # endregion
)
def trigger_download(n_clicks, filename_input, store, extrema_mode):
    """Downloads compact selected ToMs from the GP review store."""
    logger.debug("GP download: filename=%s", filename_input)
    if not n_clicks or not store:
        return no_update

    rows = store.get("rows") or []
    include = store.get("include") or []
    if len(include) != len(rows):
        return no_update

    body = format_compact_extrema_dat(
        rows,
        include,
        extrema_mode=extrema_mode or "max",
        max_half_width_d=store.get("max_half_width_d"),
    )
    outfile = gp_compact_extrema_download_name(filename_input)
    return dcc.send_string(body, outfile)


@callback(
    Output("graphs-container", "children", allow_duplicate=True),
    Output("store-results-data", "data", allow_duplicate=True),
    Output("gp-review-page-label", "children", allow_duplicate=True),
    Input("gp-review-prev", "n_clicks"),
    Input("gp-review-next", "n_clicks"),
    State("store-results-data", "data"),
    prevent_initial_call=True,
)
def change_gp_review_page(prev_clicks, next_clicks, store):
    """Shows the previous or next page of fit cards in Review and Export."""
    if not store or not store.get("run_id"):
        raise PreventUpdate

    triggered = callback_context.triggered_id
    if triggered not in ("gp-review-prev", "gp-review-next"):
        raise PreventUpdate

    page = int(store.get("page", 0))
    total = len(store.get("include") or [])
    if total == 0:
        raise PreventUpdate

    total_pages = max(1, math.ceil(total / PAGE_SIZE))
    if triggered == "gp-review-prev":
        page = max(0, page - 1)
    else:
        page = min(total_pages - 1, page + 1)

    entries = load_gp_review_run(store["run_id"])
    children = render_review_page(entries, page, store["include"])
    label = review_page_label(page, total)
    new_store = {**store, "page": page}
    return children, new_store, label


@callback(
    Output("store-results-data", "data", allow_duplicate=True),
    Output("graphs-container", "children", allow_duplicate=True),
    Input("select-all-btn", "n_clicks"),
    Input("unselect-all-btn", "n_clicks"),
    State("store-results-data", "data"),
    prevent_initial_call=True,
)
def gp_review_select_all(select_clicks, unselect_clicks, store):
    """Toggles include-in-export flags for every fit, then refreshes the current page."""
    if not store or not store.get("run_id"):
        raise PreventUpdate

    triggered = callback_context.triggered_id
    rows = store.get("rows") or []
    n = len(rows)
    if n == 0:
        raise PreventUpdate

    if triggered == "unselect-all-btn":
        include = [False] * n
    else:
        include = [not row.get("is_fail") for row in rows]

    page = int(store.get("page", 0))
    entries = load_gp_review_run(store["run_id"])
    children = render_review_page(entries, page, include)
    return {**store, "include": include}, children


@callback(
    Output("store-results-data", "data", allow_duplicate=True),
    Input({"type": "fit-selector", "index": ALL}, "value"),
    State({"type": "fit-selector", "index": ALL}, "id"),
    State("store-results-data", "data"),
    prevent_initial_call=True,
)
def gp_review_sync_include_checkbox(values, ids, store):
    """Persists include-in-export toggles for fits on the visible review page."""
    if not store or not ids:
        raise PreventUpdate

    include = list(store.get("include") or [])
    for val, comp_id in zip(values, ids):
        idx = comp_id["index"]
        if 0 <= idx < len(include):
            include[idx] = bool(val)
    return {**store, "include": include}


# -------------- Graphs with fits ---- two containers: Working and Final -----


@callback(
    # region unfold me
    Output("final-review-container", "style"),
    Output("live-graphs-container", "style"),
    Output("gp-live-progress-label", "style"),
    Input("finished-signal", "children"),  # this is a swithch-modes-trigger
    prevent_initial_call=True,
    # endregion
)
def switch_modes(signal):
    logger.debug("switch_modes signal=%s", signal)
    # helper callback to toggle the visibility working and review modes (once run_gp finishes).
    if signal in ("FINISHED", "FINISHED_STOPPED"):
        return {"display": "block"}, {"display": "none"}, {"display": "none"}
    return {"display": "none"}, {"display": "flex"}, {"display": "block"}


# ================= MAVKA callbacks ===================


@callback(
    Input("mavka-stop-btn", "n_clicks"),
    prevent_initial_call=True,
)
def mavka_request_batch_stop(_n_clicks):
    """Cooperative stop: finish the current fit, then exit the MAVKA batch loop."""
    request_mavka_batch_stop()


@callback(
    Output("mavka-header-area", "children"),
    Input("mavka-run-btn", "n_clicks"),
    Input("mavka-stop-btn", "n_clicks"),
    Input("mavka-finished-signal", "children"),
    prevent_initial_call=True,
)
def update_mavka_status_ui(run_clicks, stop_clicks, signal_status):
    """Updates the MAVKA working-area header badge for run, stop, and finish."""
    ctx = dash.callback_context
    if not ctx.triggered:
        return dash.no_update

    trigger_id = ctx.triggered[0]["prop_id"].split(".")[0]

    if trigger_id == "mavka-run-btn" and run_clicks > 0:
        return html.Div(
            [
                html.H6("MAVKA processing view", className="gp-card-title"),
                dbc.Badge(
                    [
                        html.I(className="bi bi-hourglass-split me-2"),
                        "RUNNING - Modelling...",
                    ],
                    color="warning",
                    className="ms-2",
                ),
            ],
            className="d-flex align-items-center mb-3",
        )

    if trigger_id == "mavka-stop-btn" and stop_clicks > 0:
        return html.Div(
            [
                html.H6("MAVKA processing view", className="gp-card-title"),
                dbc.Badge(
                    [
                        html.I(className="bi bi-pause-circle me-2"),
                        "STOPPING - finishing current fit…",
                    ],
                    color="warning",
                    className="ms-2",
                ),
            ],
            className="d-flex align-items-center mb-3",
        )

    if trigger_id == "mavka-finished-signal" and signal_status == "WAITING":
        return html.Div(
            [
                html.H6("MAVKA processing view", className="gp-card-title"),
                dbc.Badge(
                    [
                        html.I(className="bi bi-gear-wide-connected me-2"),
                        "GENERATING PLOTS...",
                    ],
                    color="info",
                    className="ms-2",
                ),
            ],
            className="d-flex align-items-center mb-3",
        )

    if trigger_id == "mavka-finished-signal" and signal_status in (
        "FINISHED",
        "FINISHED_STOPPED",
    ):
        stopped = signal_status == "FINISHED_STOPPED"
        badge_text = "STOPPED - review completed fits" if stopped else "FINISHED"
        badge_color = "warning" if stopped else "success"
        return html.Div(
            [
                html.H6("Results: photometry vs JD", className="gp-card-title"),
                dbc.Badge(
                    [
                        html.I(className="bi bi-check-all me-2"),
                        badge_text,
                    ],
                    color=badge_color,
                    className="ms-2",
                ),
            ],
            className="d-flex align-items-center mb-3",
        )

    return dash.no_update


@callback(
    Output("mavka-graphs-container", "children", allow_duplicate=True),
    Output("mavka-finished-signal", "children", allow_duplicate=True),
    Output("store-mavka-results-data", "data"),
    Output("mavka-review-page-label", "children"),
    Output("oc-export-filename", "value", allow_duplicate=True),
    Input("mavka-run-btn", "n_clicks"),
    State("store-gp-user-tab-id", "data"),
    State("store-intervals-data", "data"),
    State("view-mode-radio", "value"),
    State("mavka-extrema-mode", "value"),
    State("mavka-method", "value"),
    State("mavka-max-half-width", "value"),
    State("store-gp-lc-filename", "data"),
    State("upload-lc", "filename"),
    State("oc-tom-source", "value"),
    background=True,
    running=[
        (Output("mavka-run-btn", "disabled"), True, False),
        (Output("mavka-stop-btn", "disabled"), False, True),
    ],
    progress=[
        Output("mavka-live-progress-label", "children"),
        *_MAVKA_LIVE_SLOT_PROGRESS_OUTPUTS,
        Output("mavka-finished-signal", "children"),
    ],
    prevent_initial_call=True,
)
def run_mavka(
    set_progress,
    n_clicks,
    user_tab_id,
    intervals,
    view_mode,
    extrema_mode,
    method,
    max_half_width_raw,
    stored_lc_name,
    upload_filename,
    oc_source,
):
    """Fits one MAVKA method on every interval; sparse and failed windows become cards."""

    def _push_live(stored_entries: list, total_work: int) -> None:
        done = len(stored_entries)
        visible_page = mavka_live_visible_page_for_done_count(done)
        slots = build_mavka_live_page_slot_children(stored_entries, visible_page)
        label = mavka_live_progress_label(done, total_work)
        set_progress((label, *slots, "WAITING"))

    empty_slots = build_mavka_live_page_slot_children([], 0)
    set_progress((mavka_live_progress_label(0, 0), *empty_slots, "WAITING"))
    clear_mavka_batch_stop()
    lc_filename = _session_lc_filename(stored_lc_name, upload_filename)
    logger.debug("run_mavka started")
    lc_json_string = _read_gp_transport_json(user_tab_id)

    if extrema_mode != "min":
        error_alert = status_alert(MAXIMA_NOT_AVAILABLE, "warning")
        return error_alert, "FINISHED", None, "", no_update

    if not method:
        error_alert = status_alert("Select an approximation method.", "warning")
        return error_alert, "FINISHED", None, "", no_update

    try:
        max_half_width_d = resolve_max_half_width_d(max_half_width_raw)
    except ValueError as exc:
        error_alert = status_alert(str(exc), "warning")
        return error_alert, "FINISHED", None, "", no_update

    if not lc_json_string or not intervals:
        error_alert = status_alert(
            "Please upload both lightcurve and intervals files.", "warning"
        )
        return error_alert, "FINISHED", None, "", no_update

    view_mode = view_mode or "mag"
    try:
        lc = unpack_json_for_gp_plot(lc_json_string, view_mode=view_mode)
    except Exception as exc:
        logger.exception("MAVKA light curve unpack failed")
        error_alert = status_alert(str(exc), "danger")
        return error_alert, "FINISHED", None, "", no_update

    invert_y = bool(lc.get("is_mag"))
    y_label = lc.get("y_label") or ("Magnitude" if invert_y else "Flux")
    times_jd = np.asarray(lc["x"], dtype=float)
    photometry = np.asarray(lc["y"], dtype=float)

    total_work = len(intervals)
    _push_live([], total_work)

    stored_entries: list[dict] = []
    stopped_early = False

    for piece in intervals:
        if mavka_batch_stop_requested():
            stopped_early = True
            logger.info(
                "MAVKA batch stopped before interval (%s done)", len(stored_entries)
            )
            break

        jd_min, jd_max = piece[0], piece[1]
        lo, hi, capped = apply_half_width_cap(jd_min, jd_max, max_half_width_d)
        t_obs, y_obs = slice_interval_photometry(times_jd, photometry, lo, hi)

        fig = None
        fit = None
        try:
            fit = mavka_fit_interval(method, t_obs, y_obs, extrema_mode=extrema_mode)
            res_entry = mavka_review_entry_from_fit(fit, lo, hi, window_capped=capped)
        except Exception as exc:
            logger.warning("MAVKA interval %s–%s failed: %s", lo, hi, exc)
            res_entry = {
                "jd_min": lo,
                "jd_max": hi,
                "is_fail": True,
                "error": str(exc),
                "badge_specs": [{"label": "FAILED", "color": "danger"}],
                "method": method,
            }
        else:
            if not res_entry["is_fail"]:
                try:
                    fig = figure_from_mavka_result(
                        t_obs,
                        y_obs,
                        fit,
                        display_epoch=jd0,
                        invert_y=invert_y,
                        y_label=y_label,
                    )
                except Exception as exc:
                    logger.warning(
                        "MAVKA plot failed for interval %s–%s: %s",
                        lo,
                        hi,
                        exc,
                    )
                    res_entry["is_fail"] = True
                    res_entry["error"] = (
                        f"Fit succeeded (TOM={fit.t_ext}) but plot failed: {exc}"
                    )
                    res_entry["badge_specs"] = [{"label": "FAILED", "color": "danger"}]

        if fig is None:
            fig = figure_from_mavka_observations(
                t_obs,
                y_obs,
                display_epoch=jd0,
                invert_y=invert_y,
                y_label=y_label,
            )

        figure_json = fig.to_plotly_json() if fig is not None else None
        if figure_json is None and not res_entry["is_fail"]:
            res_entry["is_fail"] = True
            res_entry["error"] = "Missing plot for a successful MAVKA fit"
            res_entry["badge_specs"] = [{"label": "FAILED", "color": "danger"}]
        stored_entries.append(
            serialise_mavka_review_entry(res_entry, figure_json=figure_json)
        )
        _push_live(stored_entries, total_work)

        if mavka_batch_stop_requested():
            stopped_early = True
            logger.info("MAVKA batch stopped after %s fits", len(stored_entries))
            break

    if not stored_entries:
        msg = (
            "No fits completed before stop." if stopped_early else "No fits to review."
        )
        return (
            status_alert(msg, "warning"),
            "FINISHED_STOPPED" if stopped_early else "FINISHED",
            None,
            "",
            no_update,
        )

    run_id = uuid.uuid4().hex
    save_mavka_review_run(run_id, stored_entries)
    store_payload = build_mavka_review_store_payload(
        run_id,
        stored_entries,
        stopped_early=stopped_early,
        source_filename=lc_filename,
        method=method,
        max_half_width_d=max_half_width_d,
    )
    page_children = render_mavka_review_page(
        stored_entries, 0, store_payload["include"]
    )
    page_label = mavka_review_page_label(0, len(stored_entries))
    finish_signal = "FINISHED_STOPPED" if stopped_early else "FINISHED"
    oc_name = no_update
    if oc_source == "mavka":
        oc_name = oc_default_export_stem_for_source("mavka", mavka_store=store_payload)
    return page_children, finish_signal, store_payload, page_label, oc_name


@callback(
    Output("mavka-export-filename", "value"),
    Input("store-gp-lc-filename", "data"),
    Input("upload-lc", "filename"),
    Input("mavka-method", "value"),
    prevent_initial_call="initial_duplicate",
)
def update_mavka_default_filename(stored_name, upload_filename, method):
    """Default MAVKA export stem: ``{lightcurve}_{method}`` (WSAP, WSL, …)."""
    return mavka_suggested_timing_stem(
        _session_lc_filename(stored_name, upload_filename), method
    )


@callback(
    Output("mavka-download-results", "data"),
    Input("mavka-save-file-btn", "n_clicks"),
    State("mavka-export-filename", "value"),
    State("store-mavka-results-data", "data"),
    State("mavka-extrema-mode", "value"),
    State("input-period", "value"),
    State("input-epoch", "value"),
    State("mavka-method", "value"),
    prevent_initial_call=True,
)
def trigger_mavka_download(
    n_clicks,
    filename_input,
    store,
    extrema_mode,
    period,
    epoch,
    method,
):
    """Downloads compact selected ToMs from the MAVKA review store."""
    logger.debug("MAVKA download: filename=%s", filename_input)
    if not n_clicks or not store:
        return no_update

    rows = store.get("rows") or []
    include = store.get("include") or []
    if len(include) != len(rows):
        return no_update

    body = format_mavka_compact_extrema_dat(
        rows,
        include,
        extrema_mode=extrema_mode or "min",
        period=None if period in (None, "") else str(period),
        epoch=None if epoch in (None, "") else str(epoch),
        method=store.get("method") or method,
        max_half_width_d=store.get("max_half_width_d"),
    )
    outfile = mavka_compact_extrema_download_name(filename_input)
    return dcc.send_string(body, outfile)


@callback(
    Output("mavka-graphs-container", "children", allow_duplicate=True),
    Output("store-mavka-results-data", "data", allow_duplicate=True),
    Output("mavka-review-page-label", "children", allow_duplicate=True),
    Input("mavka-review-prev", "n_clicks"),
    Input("mavka-review-next", "n_clicks"),
    State("store-mavka-results-data", "data"),
    prevent_initial_call=True,
)
def change_mavka_review_page(prev_clicks, next_clicks, store):
    """Shows the previous or next page of MAVKA fit cards in Review and Export."""
    if not store or not store.get("run_id"):
        raise PreventUpdate

    triggered = callback_context.triggered_id
    if triggered not in ("mavka-review-prev", "mavka-review-next"):
        raise PreventUpdate

    page = int(store.get("page", 0))
    total = len(store.get("include") or [])
    if total == 0:
        raise PreventUpdate

    total_pages = max(1, math.ceil(total / PAGE_SIZE))
    if triggered == "mavka-review-prev":
        page = max(0, page - 1)
    else:
        page = min(total_pages - 1, page + 1)

    entries = load_mavka_review_run(store["run_id"])
    children = render_mavka_review_page(entries, page, store["include"])
    label = mavka_review_page_label(page, total)
    new_store = {**store, "page": page}
    return children, new_store, label


@callback(
    Output("store-mavka-results-data", "data", allow_duplicate=True),
    Output("mavka-graphs-container", "children", allow_duplicate=True),
    Input("mavka-select-all-btn", "n_clicks"),
    Input("mavka-unselect-all-btn", "n_clicks"),
    State("store-mavka-results-data", "data"),
    prevent_initial_call=True,
)
def mavka_review_select_all(select_clicks, unselect_clicks, store):
    """Toggles include-in-export flags for every MAVKA fit, then refreshes the page."""
    if not store or not store.get("run_id"):
        raise PreventUpdate

    triggered = callback_context.triggered_id
    rows = store.get("rows") or []
    n = len(rows)
    if n == 0:
        raise PreventUpdate

    if triggered == "mavka-unselect-all-btn":
        include = [False] * n
    else:
        include = [not row.get("is_fail") for row in rows]

    page = int(store.get("page", 0))
    entries = load_mavka_review_run(store["run_id"])
    children = render_mavka_review_page(entries, page, include)
    return {**store, "include": include}, children


@callback(
    Output("store-mavka-results-data", "data", allow_duplicate=True),
    Input({"type": "mavka-fit-selector", "index": ALL}, "value"),
    State({"type": "mavka-fit-selector", "index": ALL}, "id"),
    State("store-mavka-results-data", "data"),
    prevent_initial_call=True,
)
def mavka_review_sync_include_checkbox(values, ids, store):
    """Persists include-in-export toggles for MAVKA fits on the visible review page."""
    if not store or not ids:
        raise PreventUpdate

    include = list(store.get("include") or [])
    for val, comp_id in zip(values, ids):
        idx = comp_id["index"]
        if 0 <= idx < len(include):
            include[idx] = bool(val)
    return {**store, "include": include}


@callback(
    Output("mavka-final-review-container", "style"),
    Output("mavka-live-graphs-container", "style"),
    Output("mavka-live-progress-label", "style"),
    Input("mavka-finished-signal", "children"),
    prevent_initial_call=True,
)
def switch_mavka_modes(signal):
    """Toggles MAVKA live grid versus review once the batch finishes or stops."""
    logger.debug("switch_mavka_modes signal=%s", signal)
    if signal in ("FINISHED", "FINISHED_STOPPED"):
        return {"display": "block"}, {"display": "none"}, {"display": "none"}
    return {"display": "none"}, {"display": "flex"}, {"display": "block"}


# ================= Parabola callbacks ===================


@callback(
    Input("parabola-stop-btn", "n_clicks"),
    prevent_initial_call=True,
)
def parabola_request_batch_stop(_n_clicks):
    """Cooperative stop: finish the current fit, then exit the parabola batch loop."""
    request_parabola_batch_stop()


@callback(
    Output("parabola-header-area", "children"),
    Input("parabola-run-btn", "n_clicks"),
    Input("parabola-stop-btn", "n_clicks"),
    Input("parabola-finished-signal", "children"),
    prevent_initial_call=True,
)
def update_parabola_status_ui(run_clicks, stop_clicks, signal_status):
    """Updates the parabola working-area header badge for run, stop, and finish."""
    ctx = dash.callback_context
    if not ctx.triggered:
        return dash.no_update

    trigger_id = ctx.triggered[0]["prop_id"].split(".")[0]

    if trigger_id == "parabola-run-btn" and run_clicks > 0:
        return html.Div(
            [
                html.H6("Parabola processing view", className="gp-card-title"),
                dbc.Badge(
                    [
                        html.I(className="bi bi-hourglass-split me-2"),
                        "RUNNING - Modelling...",
                    ],
                    color="warning",
                    className="ms-2",
                ),
            ],
            className="d-flex align-items-center mb-3",
        )

    if trigger_id == "parabola-stop-btn" and stop_clicks > 0:
        return html.Div(
            [
                html.H6("Parabola processing view", className="gp-card-title"),
                dbc.Badge(
                    [
                        html.I(className="bi bi-pause-circle me-2"),
                        "STOPPING - finishing current fit…",
                    ],
                    color="warning",
                    className="ms-2",
                ),
            ],
            className="d-flex align-items-center mb-3",
        )

    if trigger_id == "parabola-finished-signal" and signal_status == "WAITING":
        return html.Div(
            [
                html.H6("Parabola processing view", className="gp-card-title"),
                dbc.Badge(
                    [
                        html.I(className="bi bi-gear-wide-connected me-2"),
                        "GENERATING PLOTS...",
                    ],
                    color="info",
                    className="ms-2",
                ),
            ],
            className="d-flex align-items-center mb-3",
        )

    if trigger_id == "parabola-finished-signal" and signal_status in (
        "FINISHED",
        "FINISHED_STOPPED",
    ):
        stopped = signal_status == "FINISHED_STOPPED"
        badge_text = "STOPPED - review completed fits" if stopped else "FINISHED"
        badge_color = "warning" if stopped else "success"
        return html.Div(
            [
                html.H6("Results: photometry vs JD", className="gp-card-title"),
                dbc.Badge(
                    [
                        html.I(className="bi bi-check-all me-2"),
                        badge_text,
                    ],
                    color=badge_color,
                    className="ms-2",
                ),
            ],
            className="d-flex align-items-center mb-3",
        )

    return dash.no_update


@callback(
    Output("parabola-graphs-container", "children", allow_duplicate=True),
    Output("parabola-finished-signal", "children", allow_duplicate=True),
    Output("store-parabola-results-data", "data"),
    Output("parabola-review-page-label", "children"),
    Output("oc-export-filename", "value", allow_duplicate=True),
    Input("parabola-run-btn", "n_clicks"),
    State("store-gp-user-tab-id", "data"),
    State("store-intervals-data", "data"),
    State("view-mode-radio", "value"),
    State("parabola-extrema-mode", "value"),
    State("parabola-use-weights", "value"),
    State("parabola-max-half-width", "value"),
    State("store-gp-lc-filename", "data"),
    State("upload-lc", "filename"),
    State("oc-tom-source", "value"),
    background=True,
    running=[
        (Output("parabola-run-btn", "disabled"), True, False),
        (Output("parabola-stop-btn", "disabled"), False, True),
    ],
    progress=[
        Output("parabola-live-progress-label", "children"),
        *_PARABOLA_LIVE_SLOT_PROGRESS_OUTPUTS,
        Output("parabola-finished-signal", "children"),
    ],
    prevent_initial_call=True,
)
def run_parabola(
    set_progress,
    n_clicks,
    user_tab_id,
    intervals,
    view_mode,
    extrema_mode,
    use_weights,
    max_half_width_raw,
    stored_lc_name,
    upload_filename,
    oc_source,
):
    """Fits a local parabola on every interval; sparse and failed windows become cards."""

    def _push_live(stored_entries: list, total_work: int) -> None:
        done = len(stored_entries)
        visible_page = parabola_live_visible_page_for_done_count(done)
        slots = build_parabola_live_page_slot_children(stored_entries, visible_page)
        label = parabola_live_progress_label(done, total_work)
        set_progress((label, *slots, "WAITING"))

    empty_slots = build_parabola_live_page_slot_children([], 0)
    set_progress((parabola_live_progress_label(0, 0), *empty_slots, "WAITING"))
    lc_filename = _session_lc_filename(stored_lc_name, upload_filename)
    clear_parabola_batch_stop()
    logger.debug("run_parabola started")
    lc_json_string = _read_gp_transport_json(user_tab_id)

    if extrema_mode not in ("min", "max"):
        error_alert = status_alert("Select Search minima or Search maxima.", "warning")
        return error_alert, "FINISHED", None, "", no_update

    try:
        max_half_width_d = resolve_max_half_width_d(max_half_width_raw)
    except ValueError as exc:
        error_alert = status_alert(str(exc), "warning")
        return error_alert, "FINISHED", None, "", no_update

    if not lc_json_string or not intervals:
        error_alert = status_alert(
            "Please upload both lightcurve and intervals files.", "warning"
        )
        return error_alert, "FINISHED", None, "", no_update

    view_mode = view_mode or "mag"
    try:
        lc = unpack_json_for_gp_plot(lc_json_string, view_mode=view_mode)
    except Exception as exc:
        logger.exception("Parabola light curve unpack failed")
        error_alert = status_alert(str(exc), "danger")
        return error_alert, "FINISHED", None, "", no_update

    invert_y = bool(lc.get("is_mag"))
    y_label = lc.get("y_label") or ("Magnitude" if invert_y else "Flux")
    times_jd = np.asarray(lc["x"], dtype=float)
    photometry = np.asarray(lc["y"], dtype=float)
    phot_err = lc.get("err")
    if phot_err is not None:
        phot_err = np.asarray(phot_err, dtype=float)

    total_work = len(intervals)
    _push_live([], total_work)

    stored_entries: list[dict] = []
    stopped_early = False

    for piece in intervals:
        if parabola_batch_stop_requested():
            stopped_early = True
            logger.info(
                "Parabola batch stopped before interval (%s done)", len(stored_entries)
            )
            break

        jd_min, jd_max = piece[0], piece[1]
        fig = None
        fit = None
        win_lo, win_hi = float(jd_min), float(jd_max)
        try:
            fit = parabola_fit_interval(
                times_jd,
                photometry,
                phot_err,
                jd_min,
                jd_max,
                working_domain=view_mode,
                extrema_mode=extrema_mode,
                use_weights=bool(use_weights),
                max_half_width_d=max_half_width_d,
            )
            res_entry = parabola_review_entry_from_fit(fit)
            win_lo, win_hi = float(fit.jd_min), float(fit.jd_max)
        except Exception as exc:
            logger.warning("Parabola interval %s–%s failed: %s", jd_min, jd_max, exc)
            res_entry = {
                "jd_min": jd_min,
                "jd_max": jd_max,
                "is_fail": True,
                "error": str(exc),
                "badge_specs": [{"label": "FAILED", "color": "danger"}],
            }

        t_mask = (
            (times_jd >= win_lo)
            & (times_jd <= win_hi)
            & np.isfinite(times_jd)
            & np.isfinite(photometry)
        )
        t_plot = times_jd[t_mask]
        y_plot = photometry[t_mask]

        if not res_entry["is_fail"] and fit is not None:
            try:
                fig = figure_from_parabola_result(
                    t_plot,
                    y_plot,
                    fit,
                    display_epoch=jd0,
                    invert_y=invert_y,
                    y_label=y_label,
                )
            except Exception as exc:
                logger.warning(
                    "Parabola plot failed for interval %s–%s: %s",
                    jd_min,
                    jd_max,
                    exc,
                )
                res_entry["is_fail"] = True
                res_entry["error"] = (
                    f"Fit succeeded (ToM={fit.t_ext}) but plot failed: {exc}"
                )
                res_entry["badge_specs"] = [{"label": "FAILED", "color": "danger"}]

        if fig is None:
            fig = figure_from_parabola_observations(
                t_plot,
                y_plot,
                display_epoch=jd0,
                invert_y=invert_y,
                y_label=y_label,
            )

        figure_json = fig.to_plotly_json() if fig is not None else None
        if figure_json is None and not res_entry["is_fail"]:
            res_entry["is_fail"] = True
            res_entry["error"] = "Missing plot for a successful parabola fit"
            res_entry["badge_specs"] = [{"label": "FAILED", "color": "danger"}]
        stored_entries.append(
            serialise_parabola_review_entry(res_entry, figure_json=figure_json)
        )
        _push_live(stored_entries, total_work)

        if parabola_batch_stop_requested():
            stopped_early = True
            logger.info("Parabola batch stopped after %s fits", len(stored_entries))
            break

    if not stored_entries:
        msg = (
            "No fits completed before stop." if stopped_early else "No fits to review."
        )
        return (
            status_alert(msg, "warning"),
            "FINISHED_STOPPED" if stopped_early else "FINISHED",
            None,
            "",
            no_update,
        )

    run_id = uuid.uuid4().hex
    save_parabola_review_run(run_id, stored_entries)
    store_payload = build_parabola_review_store_payload(
        run_id,
        stored_entries,
        stopped_early=stopped_early,
        source_filename=lc_filename,
        extrema_mode=extrema_mode,
        use_weights=bool(use_weights),
        max_half_width_d=max_half_width_d,
    )
    page_children = render_parabola_review_page(
        stored_entries, 0, store_payload["include"]
    )
    page_label = parabola_review_page_label(0, len(stored_entries))
    finish_signal = "FINISHED_STOPPED" if stopped_early else "FINISHED"
    oc_name = no_update
    if oc_source == "parabola":
        oc_name = oc_default_export_stem_for_source(
            "parabola", parabola_store=store_payload
        )
    return page_children, finish_signal, store_payload, page_label, oc_name


@callback(
    Output("parabola-export-filename", "value"),
    Input("store-gp-lc-filename", "data"),
    Input("upload-lc", "filename"),
    prevent_initial_call="initial_duplicate",
)
def update_parabola_default_filename(stored_name, upload_filename):
    """Default parabola export stem: ``{lightcurve}_parabola``."""
    return parabola_suggested_timing_stem(
        _session_lc_filename(stored_name, upload_filename)
    )


@callback(
    Output("parabola-download-results", "data"),
    Input("parabola-save-file-btn", "n_clicks"),
    State("parabola-export-filename", "value"),
    State("store-parabola-results-data", "data"),
    State("parabola-extrema-mode", "value"),
    State("input-period", "value"),
    State("input-epoch", "value"),
    prevent_initial_call=True,
)
def trigger_parabola_download(
    n_clicks,
    filename_input,
    store,
    extrema_mode,
    period,
    epoch,
):
    """Downloads compact selected ToMs from the parabola review store."""
    logger.debug("Parabola download: filename=%s", filename_input)
    if not n_clicks or not store:
        return no_update

    rows = store.get("rows") or []
    include = store.get("include") or []
    if len(include) != len(rows):
        return no_update

    body = format_parabola_compact_extrema_dat(
        rows,
        include,
        extrema_mode=extrema_mode or store.get("extrema_mode") or "min",
        period=None if period in (None, "") else str(period),
        epoch=None if epoch in (None, "") else str(epoch),
        use_weights=store.get("use_weights"),
        max_half_width_d=store.get("max_half_width_d"),
    )
    outfile = parabola_compact_extrema_download_name(filename_input)
    return dcc.send_string(body, outfile)


@callback(
    Output("parabola-graphs-container", "children", allow_duplicate=True),
    Output("store-parabola-results-data", "data", allow_duplicate=True),
    Output("parabola-review-page-label", "children", allow_duplicate=True),
    Input("parabola-review-prev", "n_clicks"),
    Input("parabola-review-next", "n_clicks"),
    State("store-parabola-results-data", "data"),
    prevent_initial_call=True,
)
def change_parabola_review_page(prev_clicks, next_clicks, store):
    """Shows the previous or next page of parabola fit cards in Review and Export."""
    if not store or not store.get("run_id"):
        raise PreventUpdate

    triggered = callback_context.triggered_id
    if triggered not in ("parabola-review-prev", "parabola-review-next"):
        raise PreventUpdate

    page = int(store.get("page", 0))
    total = len(store.get("include") or [])
    if total == 0:
        raise PreventUpdate

    total_pages = max(1, math.ceil(total / PAGE_SIZE))
    if triggered == "parabola-review-prev":
        page = max(0, page - 1)
    else:
        page = min(total_pages - 1, page + 1)

    entries = load_parabola_review_run(store["run_id"])
    children = render_parabola_review_page(entries, page, store["include"])
    label = parabola_review_page_label(page, total)
    new_store = {**store, "page": page}
    return children, new_store, label


@callback(
    Output("store-parabola-results-data", "data", allow_duplicate=True),
    Output("parabola-graphs-container", "children", allow_duplicate=True),
    Input("parabola-select-all-btn", "n_clicks"),
    Input("parabola-unselect-all-btn", "n_clicks"),
    State("store-parabola-results-data", "data"),
    prevent_initial_call=True,
)
def parabola_review_select_all(select_clicks, unselect_clicks, store):
    """Toggles include-in-export flags for every parabola fit, then refreshes the page."""
    if not store or not store.get("run_id"):
        raise PreventUpdate

    triggered = callback_context.triggered_id
    rows = store.get("rows") or []
    n = len(rows)
    if n == 0:
        raise PreventUpdate

    if triggered == "parabola-unselect-all-btn":
        include = [False] * n
    else:
        include = [not row.get("is_fail") for row in rows]

    page = int(store.get("page", 0))
    entries = load_parabola_review_run(store["run_id"])
    children = render_parabola_review_page(entries, page, include)
    return {**store, "include": include}, children


@callback(
    Output("store-parabola-results-data", "data", allow_duplicate=True),
    Input({"type": "parabola-fit-selector", "index": ALL}, "value"),
    State({"type": "parabola-fit-selector", "index": ALL}, "id"),
    State("store-parabola-results-data", "data"),
    prevent_initial_call=True,
)
def parabola_review_sync_include_checkbox(values, ids, store):
    """Persists include-in-export toggles for parabola fits on the visible review page."""
    if not store or not ids:
        raise PreventUpdate

    include = list(store.get("include") or [])
    for val, comp_id in zip(values, ids):
        idx = comp_id["index"]
        if 0 <= idx < len(include):
            include[idx] = bool(val)
    return {**store, "include": include}


@callback(
    Output("parabola-final-review-container", "style"),
    Output("parabola-live-graphs-container", "style"),
    Output("parabola-live-progress-label", "style"),
    Input("parabola-finished-signal", "children"),
    prevent_initial_call=True,
)
def switch_parabola_modes(signal):
    """Toggles parabola live grid versus review once the batch finishes or stops."""
    logger.debug("switch_parabola_modes signal=%s", signal)
    if signal in ("FINISHED", "FINISHED_STOPPED"):
        return {"display": "block"}, {"display": "none"}, {"display": "none"}
    return {"display": "none"}, {"display": "flex"}, {"display": "block"}


def _oc_parse_delta_e(value) -> int:
    """Parses a cycle-shift ΔE from the sidebar number input.

    Args:
        value: Raw ``oc-shift-delta-e`` value.

    Returns:
        int: Integer cycle offset.

    Raises:
        ValueError: If the value is missing or not an integer.
    """
    if value is None or value == "":
        raise ValueError("Set ΔE to an integer (for example +1 or −1).")
    as_float = float(value)
    as_int = int(as_float)
    if as_int != as_float:
        raise ValueError("ΔE must be an integer.")
    return as_int


@callback(
    Output("oc-input-period", "value"),
    Output("oc-input-epoch", "value"),
    Input("oc-take-from-lc-btn", "n_clicks"),
    State("input-period", "value"),
    State("input-epoch", "value"),
    prevent_initial_call=True,
)
def oc_take_from_lightcurve(n_clicks, period, epoch):
    """Copies accordion 1 P and Epoch into the O-C fields, overwriting them."""
    if not n_clicks:
        raise PreventUpdate
    return period, epoch


@callback(
    Output("oc-export-filename", "value"),
    Input("oc-tom-source", "value"),
    State("store-results-data", "data"),
    State("store-mavka-results-data", "data"),
    State("store-parabola-results-data", "data"),
    State("store-oc-uploaded-toms", "data"),
    prevent_initial_call=True,
)
def update_oc_export_filename(source, gp_store, mavka_store, parabola_store, uploaded):
    """Sets the O-C export stem from the ToM source that is currently selected.

    Args:
        source: Radio value ``gp``, ``mavka``, ``parabola``, or ``upload``.
        gp_store: GP review store (filename stamped at GP run time).
        mavka_store: MAVKA review store (filename stamped at MAVKA run time).
        parabola_store: Parabola review store (filename stamped at parabola run time).
        uploaded: Compact ToM upload payload.

    Returns:
        str: Timing-export stem plus ``_oc`` (or ``results_oc``).
    """
    return oc_default_export_stem_for_source(
        source or "gp",
        gp_store=gp_store,
        mavka_store=mavka_store,
        parabola_store=parabola_store,
        uploaded=uploaded,
    )


@callback(
    Output("store-oc-uploaded-toms", "data"),
    Output("upload-oc-toms-text", "children"),
    Output(upload_detail_id("oc-toms"), "children"),
    Output("oc-tom-source", "value"),
    Output("oc-export-filename", "value", allow_duplicate=True),
    Output("oc-sidebar-feedback", "children", allow_duplicate=True),
    Input("upload-oc-toms", "contents"),
    State("upload-oc-toms", "filename"),
    State("oc-toms-append-switch", "value"),
    State("store-oc-uploaded-toms", "data"),
    prevent_initial_call=True,
)
def upload_oc_toms(contents, filename, append, current_store):
    """Parses one or several compact ToM files and selects the Upload source.

    With the append switch on, the files are merged into the loaded timings
    (exact duplicates are skipped); otherwise the first file replaces them and
    the remaining files are merged into it. Any unreadable file stops the whole
    batch and nothing is stored.

    Args:
        contents: List of ``dcc.Upload`` base64 contents.
        filename: List of uploaded file names.
        append: Append switch value.
        current_store: Current ``store-oc-uploaded-toms`` payload.

    Returns:
        tuple: Store, status chip, failure detail, source radio, export stem,
        and an optional notice about skipped duplicates.
    """
    if not contents:
        raise PreventUpdate
    contents_list = contents if isinstance(contents, list) else [contents]
    names_list = filename if isinstance(filename, list) else [filename]
    current_name = None
    try:
        store = current_store if append else None
        total_added = 0
        total_skipped = 0
        for item, item_name in zip(contents_list, names_list):
            current_name = item_name or "timings.dat"
            _content_type, content_string = item.split(",", 1)
            text = base64.b64decode(content_string).decode("utf-8")
            records, metadata_lines = parse_compact_tom_contents(text)
            logger.info("O-C timings upload: %s (%s ToMs)", current_name, len(records))
            if store is None:
                store = new_upload_store(current_name, records, metadata_lines)
                total_added += len(records)
            else:
                store, n_added, n_skipped = append_upload_store(
                    store, current_name, records, metadata_lines
                )
                total_added += n_added
                total_skipped += n_skipped
        notice = None
        if total_skipped:
            notice = status_alert(
                f"{total_skipped} exact duplicate ToM(s) skipped; "
                f"{total_added} added.",
                "info",
            )
        return (
            store,
            _gp_upload_status(upload_summary_text(store), tone="ok"),
            None,
            "upload",
            oc_default_export_stem(store["filename"]),
            notice,
        )
    except Exception as exc:
        logger.error("O-C timings upload failed: %s", current_name)
        logger.error(traceback.format_exc())
        return (
            no_update,
            _gp_upload_status(current_name or "timings.dat", tone="error"),
            upload_failure_detail(
                "Timings upload failed",
                f"{current_name}: {exc}",
            ),
            no_update,
            no_update,
            no_update,
        )


@callback(
    Output("store-oc-uploaded-toms", "data", allow_duplicate=True),
    Output("upload-oc-toms-text", "children", allow_duplicate=True),
    Output(upload_detail_id("oc-toms"), "children", allow_duplicate=True),
    Output("upload-oc-toms", "contents"),
    Input("oc-toms-clear-btn", "n_clicks"),
    prevent_initial_call=True,
)
def clear_oc_toms(n_clicks):
    """Empties the loaded timings so the next file starts a new list.

    The upload ``contents`` are reset so the same file can be loaded again.

    Args:
        n_clicks: Clear button click count.

    Returns:
        tuple: Empty store, placeholder chip, empty detail, reset contents.
    """
    if not n_clicks:
        raise PreventUpdate
    return None, upload_placeholder(), None, None


@callback(
    Output("oc-view-title", "children"),
    Input("oc-tom-source", "value"),
)
def oc_sync_view_title(source):
    """Sets the O-C card title from the selected ToM source.

    Args:
        source (str | None): ``gp``, ``mavka``, ``parabola``, or ``upload``.

    Returns:
        str: ``O-C (GP)``, ``O-C (MAVKA)``, ``O-C (parabola)``, or ``O-C (upload)``.
    """
    return _oc_source_title(source)


@callback(
    Output("oc-shift-at-time", "value"),
    Input("oc-graph", "clickData"),
    State("store-oc-plot-data", "data"),
    prevent_initial_call=True,
)
def oc_fill_at_time_from_point(click_data, payload):
    """Copies observed MJD of the clicked O-C point into At ≥.

    Args:
        click_data: Dash ``oc-graph.clickData`` payload.
        payload (dict | None): Last plotted O-C store.

    Returns:
        float: Observed display MJD.

    Raises:
        PreventUpdate: If the click has no usable O-C point.
    """
    try:
        at_mjd = at_mjd_from_oc_click(click_data, payload, display_epoch=jd0)
    except ValueError:
        raise PreventUpdate
    logger.info("O-C click set At ≥ to %s %.6f", page_time_label(), at_mjd)
    return at_mjd


@callback(
    Output("store-oc-cycle-shifts", "data"),
    Output("oc-sidebar-feedback", "children"),
    Input("oc-shift-add-btn", "n_clicks"),
    State("oc-shift-at-time", "value"),
    State("oc-shift-delta-e", "value"),
    State("store-oc-cycle-shifts", "data"),
    prevent_initial_call=True,
)
def oc_add_cycle_shift(n_clicks, at_time, delta_e, rows):
    """Appends one cycle correction from the sidebar fields."""
    if not n_clicks:
        raise PreventUpdate
    try:
        if at_time is None or at_time == "":
            raise ValueError(f"Set the at-time ({page_time_label()}).")
        at_mjd = float(at_time)
        if not np.isfinite(at_mjd):
            raise ValueError(f"At-time must be a finite {page_time_label()}.")
        delta = _oc_parse_delta_e(delta_e)
    except (TypeError, ValueError) as exc:
        return no_update, status_alert(str(exc), "warning")
    stored = list(rows or [])
    stored.append({"at_mjd": at_mjd, "delta_e": delta})
    return stored, None


@callback(
    Output("store-oc-cycle-shifts", "data", allow_duplicate=True),
    Input({"type": "oc-shift-remove", "index": ALL}, "n_clicks"),
    State("store-oc-cycle-shifts", "data"),
    prevent_initial_call=True,
)
def oc_remove_cycle_shift(n_clicks, rows):
    """Removes one cycle correction from the stored list."""
    triggered = callback_context.triggered_id
    if not isinstance(triggered, dict) or not rows:
        raise PreventUpdate
    if not n_clicks or not any(n_clicks):
        raise PreventUpdate
    index = triggered.get("index")
    stored = list(rows)
    if not isinstance(index, int) or index < 0 or index >= len(stored):
        raise PreventUpdate
    stored.pop(index)
    return stored


@callback(
    Output("oc-cycle-shift-list", "children"),
    Input("store-oc-cycle-shifts", "data"),
)
def oc_render_cycle_shift_list(rows):
    """Redraws the cycle-correction list from the store."""
    return _render_oc_shift_list(rows)


@callback(
    Output("store-oc-plot-data", "data"),
    Output("store-oc-period-correct", "data", allow_duplicate=True),
    Output("oc-plot-feedback", "children"),
    Input("oc-plot-btn", "n_clicks"),
    State("oc-tom-source", "value"),
    State("oc-input-period", "value"),
    State("oc-input-epoch", "value"),
    State("store-oc-cycle-shifts", "data"),
    State("store-results-data", "data"),
    State("store-mavka-results-data", "data"),
    State("store-parabola-results-data", "data"),
    State("store-oc-uploaded-toms", "data"),
    prevent_initial_call=True,
)
def oc_plot(
    n_clicks,
    source,
    period,
    epoch,
    shift_rows,
    gp_store,
    mavka_store,
    parabola_store,
    uploaded,
):
    """Computes Step 1 O-C for the selected ToM source.

    The figure is drawn by ``oc_redraw_figure``. Overlay from a previous
    Correct period is cleared; trial P/Epoch are not written here.

    Args:
        n_clicks: Plot button click count.
        source: ToM radio value ``gp``, ``mavka``, ``parabola``, or ``upload``.
        period: Trial period in days.
        epoch: Trial epoch as display MJD offset.
        shift_rows: Stored cycle-correction rows.
        gp_store: GP review store.
        mavka_store: MAVKA review store.
        parabola_store: Parabola review store.
        uploaded: Compact ToM upload payload.

    Returns:
        tuple: Plot payload, cleared period-correct store, and optional alert.
    """
    if not n_clicks:
        raise PreventUpdate
    try:
        t0_jd = absolute_jd_from_display_epoch(epoch, jd0)
        if t0_jd is None:
            raise ValueError(f"Set the O-C epoch ({page_time_label()}).")
        if period is None or period == "":
            raise ValueError("Set the O-C period P (days).")
        p0 = float(period)
        source_key = source or "gp"
        if source_key == "gp":
            records = toms_from_review_store(gp_store)
        elif source_key == "mavka":
            records = toms_from_review_store(mavka_store)
        elif source_key == "parabola":
            records = toms_from_review_store(parabola_store)
        elif source_key == "upload":
            records = uploaded_toms_from_store(uploaded)
        else:
            raise ValueError(f"Unknown ToM source: {source_key!r}.")
        shifts = cycle_shifts_from_store(shift_rows, display_epoch=jd0)
        payload = compute_step1_oc(
            records,
            t0_jd=t0_jd,
            p0=p0,
            cycle_shifts=shifts or None,
            source=source_key,
        )
        if source_key == "upload" and isinstance(uploaded, dict):
            payload["source_metadata_lines"] = list(
                uploaded.get("metadata_lines") or []
            )
        payload["figure_revision"] = uuid.uuid4().hex
        return payload, None, None
    except Exception as exc:
        logger.error("O-C plot failed: %s", exc)
        return (
            no_update,
            no_update,
            status_alert(str(exc), "warning"),
        )


@callback(
    Output("oc-graph", "figure"),
    Input("store-oc-plot-data", "data"),
    Input("store-oc-fit-range", "data"),
    Input("store-oc-period-correct", "data"),
    Input("oc-axis-seconds-switch", "value"),
)
def oc_redraw_figure(payload, fit_range, period_correct, axis_seconds):
    """Redraws the O-C graph from the plot store, fit window, and overlay.

    Args:
        payload (dict | None): Last plotted O-C store.
        fit_range (dict | None): Cycle-window store.
        period_correct (dict | None): Proposed linear-fit overlay.
        axis_seconds (bool | None): ``True`` when the axis is in seconds.

    Returns:
        plotly.graph_objects.Figure: O-C figure, or a blank axes if unplotted.
    """
    in_seconds = bool(axis_seconds)
    if not payload:
        return _oc_empty_figure(axis_seconds=in_seconds)
    return _build_oc_figure(
        payload,
        fit_range=fit_range,
        period_correct=period_correct,
        axis_seconds=in_seconds,
    )


@callback(
    Output("oc-fit-range-status", "children"),
    Input("store-oc-plot-data", "data"),
    Input("store-oc-fit-range", "data"),
)
def oc_fit_range_status(payload, fit_range):
    """Shows the cycle window used for period correction.

    Args:
        payload (dict | None): Last plotted O-C store.
        fit_range (dict | None): Cycle-window store.

    Returns:
        str: Fit-range caption.
    """
    return _oc_fit_range_status_text(payload, fit_range)


@callback(
    Output("oc-period-correct-status", "children"),
    Input("store-oc-period-correct", "data"),
)
def oc_period_correct_status(result):
    """Shows N, slope, proposed P/Epoch, and RMS after Correct period.

    Args:
        result (dict | None): Period-correction store.

    Returns:
        str: Proposed-ephemeris caption.
    """
    return _oc_period_correct_status_text(result)


@callback(
    Output("oc-use-visible-range-btn", "disabled"),
    Output("oc-restore-full-btn", "disabled"),
    Output("oc-correct-period-btn", "disabled"),
    Output("oc-adopt-ephemeris-btn", "disabled"),
    Input("store-oc-plot-data", "data"),
    Input("store-oc-fit-range", "data"),
    Input("store-oc-period-correct", "data"),
)
def oc_period_correct_button_state(payload, fit_range, period_correct):
    """Enables plot-strip and sidebar actions only when they can apply.

    Args:
        payload (dict | None): Last plotted O-C store.
        fit_range (dict | None): Cycle-window store.
        period_correct (dict | None): Proposed ephemeris store.

    Returns:
        tuple: Disabled flags for visible-range, restore, correct, and adopt.
    """
    has_plot = bool(payload)
    has_window = normalize_fit_range(fit_range) is not None
    has_proposal = bool(period_correct)
    return (
        not has_plot,
        (not has_plot) or (not has_window),
        not has_plot,
        not has_proposal,
    )


@callback(
    Output("store-oc-fit-range", "data"),
    Output("store-oc-period-correct", "data", allow_duplicate=True),
    Output("oc-fit-range-feedback", "children"),
    Input("oc-use-visible-range-btn", "n_clicks"),
    State("oc-graph", "relayoutData"),
    State("store-oc-plot-data", "data"),
    prevent_initial_call=True,
)
def oc_use_visible_range(n_clicks, relayout_data, payload):
    """Stores the visible cycle window as the period-correction fit mask.

    Args:
        n_clicks: Button click count.
        relayout_data: Latest ``oc-graph`` relayout payload.
        payload (dict | None): Last plotted O-C store.

    Returns:
        tuple: Fit-range store, cleared overlay, and optional alert.
    """
    if not n_clicks:
        raise PreventUpdate
    try:
        if not payload:
            raise ValueError("Plot the O-C first.")
        e_lo, e_hi = cycle_range_from_relayout(relayout_data)
        cycle_e = np.asarray(payload["E"], dtype=float)
        n_in = int(np.count_nonzero(mask_by_cycle_range(cycle_e, e_lo, e_hi)))
        if n_in < 2:
            raise ValueError(
                f"Visible range contains fewer than 2 O-C points (got {n_in})."
            )
        return build_fit_range_store(e_lo, e_hi), None, None
    except Exception as exc:
        logger.error("O-C visible range failed: %s", exc)
        return (
            no_update,
            no_update,
            status_alert(str(exc), "warning"),
        )


@callback(
    Output("store-oc-fit-range", "data", allow_duplicate=True),
    Output("store-oc-period-correct", "data", allow_duplicate=True),
    Output("oc-fit-range-feedback", "children", allow_duplicate=True),
    Input("oc-restore-full-btn", "n_clicks"),
    prevent_initial_call=True,
)
def oc_restore_full_range(n_clicks):
    """Clears the cycle fit mask so Correct period uses every plotted point.

    Args:
        n_clicks: Button click count.

    Returns:
        tuple: Disabled fit-range store, cleared overlay, and cleared feedback.
    """
    if not n_clicks:
        raise PreventUpdate
    return FIT_RANGE_DISABLED.copy(), None, None


@callback(
    Output("store-oc-period-correct", "data"),
    Output("oc-period-correct-feedback", "children"),
    Input("oc-correct-period-btn", "n_clicks"),
    State("store-oc-plot-data", "data"),
    State("store-oc-fit-range", "data"),
    prevent_initial_call=True,
)
def oc_correct_period(n_clicks, payload, fit_range):
    """Fits the linear O-C segment and stores a proposed P and Epoch.

    Trial input fields and the plotted O-C are left unchanged until Adopt
    and Plot.

    Args:
        n_clicks: Button click count.
        payload (dict | None): Last plotted O-C store.
        fit_range (dict | None): Cycle-window store.

    Returns:
        tuple: Period-correction store and optional alert.
    """
    if not n_clicks:
        raise PreventUpdate
    try:
        window = normalize_fit_range(fit_range)
        if window is None:
            result = correct_period_from_oc_payload(payload)
        else:
            result = correct_period_from_oc_payload(
                payload, e_min=window[0], e_max=window[1]
            )
        return result, None
    except Exception as exc:
        logger.error("O-C period correction failed: %s", exc)
        return no_update, status_alert(str(exc), "warning")


@callback(
    Output("oc-input-period", "value", allow_duplicate=True),
    Output("oc-input-epoch", "value", allow_duplicate=True),
    Output("oc-period-correct-feedback", "children", allow_duplicate=True),
    Input("oc-adopt-ephemeris-btn", "n_clicks"),
    State("store-oc-period-correct", "data"),
    prevent_initial_call=True,
)
def oc_adopt_ephemeris(n_clicks, result):
    """Writes the proposed P and Epoch into the trial fields without replotting.

    Args:
        n_clicks: Button click count.
        result (dict | None): Period-correction store.

    Returns:
        tuple: Trial P, trial Epoch (display MJD), and a short status alert.
    """
    if not n_clicks:
        raise PreventUpdate
    if not result:
        return no_update, no_update, status_alert("Correct period first.", "warning")
    period = float(result["p_corrected"])
    epoch = display_epoch_offset(result["t0_corrected_jd"], jd0)
    return (
        period,
        epoch,
        status_alert(
            "Adopted into P and Epoch. Press Plot to rebuild the O-C.", "success"
        ),
    )


@callback(
    Output("oc-download-results", "data"),
    Output("oc-plot-feedback", "children", allow_duplicate=True),
    Input("oc-download-btn", "n_clicks"),
    State("oc-export-filename", "value"),
    State("store-oc-plot-data", "data"),
    prevent_initial_call=True,
)
def oc_download(n_clicks, filename_input, payload):
    """Downloads the last plotted O-C table as an xmgrace ``.dat``."""
    if not n_clicks:
        raise PreventUpdate
    if not payload:
        return no_update, status_alert("Plot O-C first, then download.", "warning")
    try:
        body = format_oc_dat(payload)
        outfile = oc_export_download_name(filename_input)
        return dcc.send_string(body, outfile), None
    except Exception as exc:
        logger.error("O-C export failed: %s", exc)
        return no_update, status_alert(str(exc), "danger")
