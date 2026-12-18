"""GP-style Plotly figures for the Lightcurve processor.

Adopted from ``auxiliary/trend/detrend_figures.py`` (same marker, font, and
margins as the GP prep plot). Do not use Discovery's ``px.scatter`` builder
here.
"""

from __future__ import annotations

import logging
import re

import numpy as np
import plotly.graph_objects as go
from skvo_veb.utils.lc_config import DEFAULT_EPOCH_JD, TIME_AXIS_MJD, normalize_time_axis_mode
from skvo_veb.utils.lc_figure import (
    absolute_jd_to_plot_x,
    apply_time_xaxis_format,
    time_axis_xaxis_title,
)
from skvo_veb.utils.lc_interaction import (
    apply_selectedpoints_to_figure,
    apply_zoom_store_to_figure,
    plot_x_to_jd,
)
from skvo_veb.utils.lc_processor.view import point_label_name

logger = logging.getLogger(__name__)

PLOT_TOOL_OFF = "off"
PLOT_TOOL_ADD = "add"
PLOT_TOOL_DELETE = "delete"
PLOT_TOOL_ADD_EXT = "add_ext"
PLOT_TOOL_DELETE_EXT = "delete_ext"
PLOT_TOOL_ADD_INTERVAL = "add_int"
PLOT_TOOL_DELETE_INTERVAL = "delete_int"
DELETE_KNOT_HIT_FRAC = 0.02
_SHAPE_X0_RE = re.compile(r"^shapes\[(\d+)\]\.x0$")

# Observed scatter: size 4, opacity 0.7 (same numbers as the GP prep plot).
_PHOT_MARKER = dict(size=4, color="blue", opacity=0.7, line=dict(width=0.5, color="White"))
# Rough-extrema marks on plot 1. Edit symbol / colour / size here.
# No outline: a white hairline washes the fill out. Opacity stays 1 so
# Plotly selection-dimming does not turn them grey.
EXTREMA_MARKER = dict(
    symbol="diamond",
    size=9,
    # color="#ff8c00",
    color="lightgreen",
    opacity=1.0,
)
KNOT_SHAPE_NAME = "lcp-knot"
REF_EXTREMA_SHAPE_NAME = "lcp-ref-ext"
REF_EXTREMA_LINE = dict(color="#808080", width=0.5, dash="solid")
_ERROR_STYLE = dict(
    type="data",
    visible=True,
    thickness=1,
    width=0,
    color="rgba(100, 100, 100, 0.3)",
)
# _LABEL_COLORS = qualitative.Plotly    # pale shades
# _LABEL_COLORS = qualitative.D3        # stronger contrast
# _LABEL_COLORS = qualitative.Dark24    # 24 distinct colours
# _LABEL_COLORS = qualitative.Safe      # colour-blind safer
# _LABEL_COLORS = qualitative.Bold
# handmade schema:
# Multi-label photometry. Plotly qualitative sets are either short (then they
# wrap) or neighbouring hues look the same. Edit this list; order is the
# assignment order. It wraps only after the last colour.
_LABEL_COLORS = [
    "#d62728",  # red
    "#1f77b4",  # blue
    "#2ca02c",  # green
    "#ff7f0e",  # orange
    "#9467bd",  # purple
    "#17becf",  # cyan
    "#8c564b",  # brown
    "#e377c2",  # magenta
    "#bcbd22",  # yellow-green
    "#000000",  # black
    "#7b3294",  # violet
    "#008837",  # forest
    "#e31a1c",  # scarlet
    "#1a1a8c",  # navy
    "#ffd92f",  # gold
    "#a65628",  # rust
    "#66c2a5",  # teal
    "#fc8d62",  # coral
    "#8da0cb",  # periwinkle
    "#e78ac3",  # pink
]

_PLOT_FONT = dict(
    family=(
        'Open Sans, -apple-system, BlinkMacSystemFont, "Segoe UI", '
        'Roboto, "Helvetica Neue", Arial, sans-serif'
    ),
    size=12,
    color="#000",
)
_PLOT_MARGIN = dict(l=10, r=10, t=20, b=40)
# Folded plots show phase -0.25 .. 1.25: points near 0 and 1 are drawn twice, so a
# minimum at phase 0 sits whole in the middle. The copy has the same perm_index in
# customdata and the id "<perm>~1", so a click on either marks the same observation.
FOLDED_PHASE_RANGE = (-0.25, 1.25)
COPY_ID_SUFFIX = "~1"
_PLOT_MARGIN_LEGEND = dict(l=10, r=140, t=20, b=40)


def graph_config(
    *,
    plot_tool: str = PLOT_TOOL_OFF,
    method: str | None = None,
    interval_control: bool = False,
    points_control: bool = False,
) -> dict:
    """Returns the Plotly config for the current knot / interval / points mode.

    Args:
        plot_tool (str): ``off``, ``add``, or ``delete``.
        method (str | None): Active smooth method id.
        interval_control (bool): When true, Box Select is available.
        points_control (bool): When true, lasso select is available for cleaning.

    Returns:
        dict: ``dcc.Graph`` config (logo off, scroll zoom on).
    """
    knots_editable = plot_tool == PLOT_TOOL_ADD and method == "spline_lsq"
    if interval_control:
        remove = ["lasso2d"]
    elif points_control:
        remove = ["select2d"]
    else:
        remove = ["select2d", "lasso2d"]
    config = {
        "displaylogo": False,
        "scrollZoom": True,
        "modeBarButtonsToRemove": remove,
        "editable": knots_editable,
    }
    if knots_editable:
        config["edits"] = {"shapePosition": True}
    return config


def residual_graph_config(*, tilt_on: bool = False) -> dict:
    """Returns the Plotly config for plot 2.

    Matches the GP prep-plot trend config: shape handles only, no
    whole-graph ``editable``.

    Args:
        tilt_on (bool): When ``True``, the local-tilt line can be dragged.

    Returns:
        dict: ``dcc.Graph`` config (logo off, scroll zoom on).
    """
    return {
        "displaylogo": False,
        "scrollZoom": True,
        "doubleClick": False,
        "edits": {"shapePosition": bool(tilt_on)},
        "modeBarButtonsToRemove": (
            ["zoomIn2d", "zoomOut2d", "lasso2d"] if tilt_on else ["lasso2d"]
        ),
    }


def _jd_to_plot_x(jd_values, time_axis_mode: str, display_epoch: float):
    """Maps absolute Julian Dates onto the plot x-axis.

    Args:
        jd_values: Scalar or array-like absolute JD.
        time_axis_mode (str): ``mjd`` or ``date``.
        display_epoch (float): MJD origin when the axis is MJD.

    Returns:
        Plot x coordinates (float array for MJD, datetime-like for date).
    """
    axis = normalize_time_axis_mode(time_axis_mode)
    return absolute_jd_to_plot_x(jd_values, axis, display_epoch)


def _error_y(obs_err: np.ndarray | None, show_errors: bool) -> dict | None:
    """Builds GP-style error bars when uncertainties are present and requested.

    Args:
        obs_err (numpy.ndarray | None): Uncertainties, or ``None``.
        show_errors (bool): Whether the user asked for error bars.

    Returns:
        dict | None: Plotly ``error_y`` payload, or ``None``.
    """
    if not show_errors or obs_err is None:
        return None
    err_arr = np.asarray(obs_err, dtype=float)
    if not np.any(np.isfinite(err_arr) & (err_arr > 0)):
        return None
    return {**_ERROR_STYLE, "array": err_arr}


def _legend_sort_key(name: str) -> tuple:
    """Sorts legend entries numerically when the name is a number.

    Args:
        name (str): Legend text.

    Returns:
        tuple: Sort key.
    """
    try:
        return (0, int(name))
    except ValueError:
        try:
            return (0, float(name))
        except ValueError:
            return (1, name.lower())


def _apply_label_legend(fig: go.Figure, *, show: bool) -> None:
    """Places a Plotly legend outside the plotting area, or hides it.

    Args:
        fig (plotly.graph_objects.Figure): Target figure.
        show (bool): ``True`` only when more than one distinct label is present.
    """
    if not show:
        fig.update_layout(showlegend=False, margin=_PLOT_MARGIN)
        return
    fig.update_layout(
        showlegend=True,
        legend=dict(
            title_text="",
            orientation="v",
            yanchor="top",
            y=1,
            xanchor="left",
            x=1.02,
            bgcolor="rgba(255,255,255,0.85)",
            borderwidth=0,
            itemsizing="constant",
        ),
        margin=_PLOT_MARGIN_LEGEND,
    )


def _add_photometry_traces(
    fig: go.Figure,
    x_mjd: np.ndarray,
    y: np.ndarray,
    obs_err: np.ndarray | None,
    *,
    labels,
    source_index: np.ndarray | None,
    show_errors: bool,
    default_name: str,
    horizontal_box_select: bool = False,
    copy_mask: np.ndarray | None = None,
) -> bool:
    """Adds photometry markers, coloured by label when labels are present.

    Unlabelled points, and a single label type, use the GP prep marker
    (blue, opacity 0.7). A legend and the qualitative palette appear only
    when two or more label types are present. ``customdata`` holds
    ``perm_index``.

    Args:
        fig (plotly.graph_objects.Figure): Target figure.
        x_mjd: Plot x coordinates.
        y (numpy.ndarray): Photometry.
        obs_err (numpy.ndarray | None): Uncertainties.
        labels: Per-point labels, or ``None``.
        source_index (numpy.ndarray | None): Permanent indices for clicks.
        show_errors (bool): Draw error bars when uncertainties exist.
        default_name (str): Trace name for unlabelled points.
        horizontal_box_select (bool): GP-style horizontal strip selection
            (green selected, dim unselected) instead of orange cleaning marks.
        copy_mask (numpy.ndarray | None): True for repeated points of an extended
            folded plot; their ids get ``COPY_ID_SUFFIX``.

    Returns:
        bool: ``True`` if a legend should be shown.
    """
    x_arr = np.asarray(x_mjd)
    n = int(x_arr.size)
    y_arr = np.asarray(y, dtype=float)
    if y_arr.size != n:
        raise ValueError(
            f"photometry length {y_arr.size} does not match time length {n}"
        )
    src = (
        np.arange(n, dtype=int)
        if source_index is None
        else np.asarray(source_index, dtype=int)
    )
    if src.size != n:
        raise ValueError(
            f"source_index length {src.size} does not match photometry length {n}"
        )
    if labels is None:
        names = np.array([None] * n, dtype=object)
    else:
        raw = np.asarray(labels, dtype=object)
        if raw.size != n:
            raise ValueError(
                f"label length {raw.size} does not match photometry length {n}"
            )
        names = np.array([point_label_name(v) for v in raw], dtype=object)
    marked = sorted({name for name in names if name is not None}, key=_legend_sort_key)

    def _add_group(mask: np.ndarray, color: str, name: str, in_legend: bool) -> None:
        if not np.any(mask):
            return
        err_slice = None if obs_err is None else np.asarray(obs_err)[mask]
        perm = np.asarray(src[mask], dtype=int)
        ids = perm.astype(str).tolist()
        if copy_mask is not None:
            ids = [
                f"{value}{COPY_ID_SUFFIX}" if is_copy else value
                for value, is_copy in zip(ids, np.asarray(copy_mask, dtype=bool)[mask])
            ]
        if horizontal_box_select:
            selected = {"marker": {"opacity": 1.0, "color": "green"}}
            unselected = {"marker": {"opacity": 0.7, "color": color}}
        else:
            selected = {"marker": {"color": "orange", "size": 6, "opacity": 1.0}}
            unselected = {"marker": {"opacity": 0.7}}
        fig.add_trace(
            go.Scattergl(
                x=x_arr[mask],
                y=y_arr[mask],
                mode="markers",
                marker=dict(_PHOT_MARKER, color=color),
                error_y=_error_y(err_slice, show_errors),
                hoverinfo="none",
                customdata=np.column_stack([perm]),
                ids=ids,
                selected=selected,
                unselected=unselected,
                showlegend=in_legend,
                name=name,
            )
        )

    unmarked = np.array([name is None for name in names], dtype=bool)
    gp_color = str(_PHOT_MARKER["color"])
    _add_group(unmarked, gp_color, default_name, False)
    show_legend = len(marked) > 1
    for i, name in enumerate(marked):
        mask = np.array([item == name for item in names], dtype=bool)
        color = (
            gp_color if not show_legend else _LABEL_COLORS[i % len(_LABEL_COLORS)]
        )
        _add_group(mask, color, name, show_legend)
    return show_legend


def _apply_y_axis_direction(fig: go.Figure, *, invert_y: bool) -> None:
    """Sets magnitude vs flux y-axis direction the same way as the GP page.

    Args:
        fig (plotly.graph_objects.Figure): Target figure.
        invert_y (bool): ``True`` for magnitude, ``False`` for flux.
    """
    fig.update_yaxes(autorange="reversed" if invert_y else True)


def apply_processor_zoom_store(
    fig: go.Figure,
    zoom: dict | None,
    *,
    time_axis_mode: str,
    domain: str,
) -> None:
    """Stamps plot-1 axis ranges from the processor zoom store.

    Used after a figure rebuild whose ``uirevision`` must change (delete).
    A missing store, a coordinate mismatch, or an autorange snapshot leaves
    the figure's own autorange untouched. No range is invented.

    Args:
        fig (plotly.graph_objects.Figure): Working figure to mutate.
        zoom (dict | None): Client zoom snapshot.
        time_axis_mode (str): Current ``mjd`` or ``date`` axis.
        domain (str): Current ``mag`` or ``flux`` domain.
    """
    apply_zoom_store_to_figure(
        fig,
        zoom,
        time_axis_mode=time_axis_mode,
        domain=domain,
    )


def empty_figure(
    *,
    xaxis_title: str,
    yaxis_title: str | None = None,
    invert_y: bool = False,
    uirevision: str = "empty",
    time_axis_mode: str = TIME_AXIS_MJD,
) -> go.Figure:
    """Returns a placeholder figure before a series is drawn.

    Args:
        xaxis_title (str): Time-axis label.
        yaxis_title (str | None): Optional y-axis label.
        invert_y (bool): Reverse the y-axis for magnitudes.
        uirevision (str): Plotly ``uirevision``.
        time_axis_mode (str): ``mjd`` or ``date``.

    Returns:
        plotly.graph_objects.Figure: Empty axes.
    """
    fig = go.Figure()
    fig.update_layout(
        xaxis_title=xaxis_title,
        yaxis_title=yaxis_title,
        template="plotly_white",
        font=_PLOT_FONT,
        margin=_PLOT_MARGIN,
        uirevision=uirevision,
        showlegend=False,
    )
    apply_time_xaxis_format(fig, phase_view=False, time_axis_mode=time_axis_mode)
    _apply_y_axis_direction(fig, invert_y=invert_y)
    return fig


def merge_knot_drag(
    knots: list[float],
    relayout_data: dict | None,
    *,
    display_epoch: float = DEFAULT_EPOCH_JD,
    time_axis_mode: str = TIME_AXIS_MJD,
) -> list[float] | None:
    """Applies shape-drag updates onto an existing knot list.

    Args:
        knots (list[float]): Current interior knot times (absolute JD).
        relayout_data (dict | None): Dash ``relayoutData`` payload.
        display_epoch (float): MJD display origin.
        time_axis_mode (str): ``mjd`` or ``date``.

    Returns:
        list[float] | None: Sorted unique knots if a drag happened; else ``None``.
    """
    if not relayout_data or not knots:
        return None
    axis = normalize_time_axis_mode(time_axis_mode)
    updates: dict[int, float] = {}
    for key, value in relayout_data.items():
        match = _SHAPE_X0_RE.match(str(key))
        if match is None:
            continue
        idx = int(match.group(1))
        try:
            updates[idx] = plot_x_to_jd(value, axis, display_epoch)
        except (TypeError, ValueError):
            continue
    if not updates:
        return None
    new_knots = list(knots)
    for idx, x_val in updates.items():
        if 0 <= idx < len(new_knots) and np.isfinite(x_val):
            new_knots[idx] = x_val
    return sorted({float(k) for k in new_knots if np.isfinite(k)})


def extract_xaxis_range_mjd(relayout_data: dict | None) -> list[float] | None:
    """Reads the plot x-axis range (display MJD) from Plotly ``relayoutData``.

    Args:
        relayout_data (dict | None): Dash ``relayoutData`` payload.

    Returns:
        list[float] | None: ``[xmin, xmax]`` in display MJD; empty list on
        autorange; ``None`` when the payload has no x-range update.
    """
    if not relayout_data:
        return None
    if relayout_data.get("xaxis.autorange"):
        return []
    if "xaxis.range[0]" in relayout_data and "xaxis.range[1]" in relayout_data:
        return [
            relayout_data["xaxis.range[0]"],
            relayout_data["xaxis.range[1]"],
        ]
    rng = relayout_data.get("xaxis.range")
    if isinstance(rng, (list, tuple)) and len(rng) == 2:
        return [rng[0], rng[1]]
    return None


def knot_hit_span_jd(
    x_range_mjd: list | None,
    t_min: float,
    t_max: float,
    *,
    display_epoch: float = DEFAULT_EPOCH_JD,
    time_axis_mode: str = TIME_AXIS_MJD,
) -> float:
    """Returns the time span used for delete-knot proximity.

    Args:
        x_range_mjd (list | None): Plot x-axis ``[min, max]`` in display units.
        t_min (float): Series start (absolute JD).
        t_max (float): Series end (absolute JD).
        display_epoch (float): MJD display origin.
        time_axis_mode (str): ``mjd`` or ``date``.

    Returns:
        float: Positive span in days.
    """
    axis = normalize_time_axis_mode(time_axis_mode)
    if x_range_mjd and len(x_range_mjd) == 2:
        lo = plot_x_to_jd(x_range_mjd[0], axis, display_epoch)
        hi = plot_x_to_jd(x_range_mjd[1], axis, display_epoch)
        span = abs(float(hi) - float(lo))
        if np.isfinite(span) and span > 0:
            return span
    return max(float(t_max) - float(t_min), 1e-12)


def knot_click_edit(
    knots: list[float],
    click_x: float,
    t_min: float,
    t_max: float,
    *,
    mode: str,
    hit_span: float | None = None,
    hit_frac: float = DELETE_KNOT_HIT_FRAC,
) -> list[float]:
    """Adds or deletes an interior knot according to the click mode.

    Args:
        knots (list[float]): Current interior knot times (absolute JD).
        click_x (float): Clicked time as absolute JD.
        t_min (float): Light-curve start (absolute JD).
        t_max (float): Light-curve end (absolute JD).
        mode (str): ``add`` or ``delete``.
        hit_span (float | None): Delete proximity window (days).
        hit_frac (float): Fraction of ``hit_span`` that counts as near.

    Returns:
        list[float]: Updated sorted unique knots strictly inside the span.
    """
    x_val = float(click_x)
    current = [float(k) for k in knots if t_min < float(k) < t_max]
    if not (t_min < x_val < t_max):
        return current
    if mode == "delete":
        if not current:
            return current
        nearest = min(current, key=lambda k: abs(k - x_val))
        span = float(hit_span) if hit_span is not None else max(t_max - t_min, 1e-12)
        hit = hit_frac * max(span, 1e-12)
        if abs(nearest - x_val) > hit:
            return current
        return sorted(k for k in current if k != nearest)
    current.append(x_val)
    return sorted(set(current))


def knot_layout_shapes(
    knots: list[float] | None,
    *,
    time_axis_mode: str,
    display_epoch: float = DEFAULT_EPOCH_JD,
    editable: bool = False,
) -> list[dict]:
    """Builds Plotly layout shapes for interior knots.

    Args:
        knots (list[float] | None): Interior knot times (absolute JD).
        time_axis_mode (str): ``mjd`` or ``date``.
        display_epoch (float): MJD display origin.
        editable (bool): Whether the lines can be dragged.

    Returns:
        list[dict]: Vertical dashed lines, or an empty list.
    """
    return _paper_vline_shapes(
        knots,
        time_axis_mode=time_axis_mode,
        display_epoch=display_epoch,
        color="#2b8a3e",
        dash="dot",
        width=1.5,
        editable=editable,
        name=KNOT_SHAPE_NAME,
    )


def ref_extrema_layout_shapes(
    times_jd: list[float] | np.ndarray | None,
    *,
    time_axis_mode: str,
    display_epoch: float = DEFAULT_EPOCH_JD,
) -> list[dict]:
    """Builds full-height vertical lines at uploaded reference JD.

    These marks are times only. They are not placed on photometry.

    Args:
        times_jd: Absolute Julian Dates.
        time_axis_mode (str): ``mjd`` or ``date``.
        display_epoch (float): MJD display origin.

    Returns:
        list[dict]: Vertical dotted lines, or an empty list.
    """
    if times_jd is None:
        return []
    return _paper_vline_shapes(
        [float(t) for t in times_jd],
        time_axis_mode=time_axis_mode,
        display_epoch=display_epoch,
        color=str(REF_EXTREMA_LINE["color"]),
        dash=str(REF_EXTREMA_LINE["dash"]),
        width=float(REF_EXTREMA_LINE["width"]),
        editable=False,
        name=REF_EXTREMA_SHAPE_NAME,
    )


def _paper_vline_shapes(
    times_jd: list[float] | None,
    *,
    time_axis_mode: str,
    display_epoch: float,
    color: str,
    dash: str,
    width: float,
    editable: bool,
    name: str,
) -> list[dict]:
    """Builds ``yref='paper'`` vertical lines at the given absolute JD.

    Args:
        times_jd: Absolute Julian Dates.
        time_axis_mode (str): ``mjd`` or ``date``.
        display_epoch (float): MJD display origin.
        color (str): Line colour.
        dash (str): Plotly dash style.
        width (float): Line width.
        editable (bool): Whether the lines can be dragged.
        name (str): Plotly shape ``name``.

    Returns:
        list[dict]: Shape dicts, or an empty list.
    """
    if not times_jd:
        return []
    axis = normalize_time_axis_mode(time_axis_mode)
    shapes = []
    for time_jd in times_jd:
        mark_x = _jd_to_plot_x(time_jd, axis, display_epoch)
        shapes.append(
            dict(
                type="line",
                name=name,
                x0=mark_x,
                x1=mark_x,
                y0=0,
                y1=1,
                yref="paper",
                editable=bool(editable),
                line=dict(color=color, width=width, dash=dash),
            )
        )
    return shapes


def trend_xy_with_gap_breaks(
    times: np.ndarray,
    trend: np.ndarray,
    break_tolerance: float | None,
) -> tuple[np.ndarray, np.ndarray]:
    """Inserts a ``NaN`` vertex wherever consecutive JD exceeds the gap.

    Works only on absolute JD and \(T\). Display \(x\) is mapped afterwards
    so a Date axis never enters this helper.

    Args:
        times (numpy.ndarray): Absolute JD.
        trend (numpy.ndarray): ``T(t_i)`` aligned with ``times``.
        break_tolerance (float | None): Gap length in days. ``None`` leaves
            the series unchanged.

    Returns:
        tuple: Possibly longer ``(jd, T)`` arrays with ``NaN`` breaks.
    """
    jd = np.asarray(times, dtype=float)
    y_line = np.asarray(trend, dtype=float)
    if (
        break_tolerance is None
        or jd.size < 2
        or y_line.size != jd.size
    ):
        return jd, y_line
    xs: list[float] = [float(jd[0])]
    ys: list[float] = [float(y_line[0])]
    gap = float(break_tolerance)
    for i in range(1, jd.size):
        if float(jd[i] - jd[i - 1]) > gap:
            xs.append(np.nan)
            ys.append(np.nan)
        xs.append(float(jd[i]))
        ys.append(float(y_line[i]))
    return np.asarray(xs, dtype=float), np.asarray(ys, dtype=float)


def _plot_x_keeping_nans(times_jd, time_axis_mode: str, display_epoch: float):
    """Maps a JD series with ``NaN`` breaks onto plot \(x\).

    Finite samples are converted with ``_jd_to_plot_x``. ``NaN`` stays a
    break (``None``) so Date-axis datetimes are never cast to float.

    Args:
        times_jd: Absolute JD, possibly with ``NaN`` gap vertices.
        time_axis_mode (str): ``mjd`` or ``date``.
        display_epoch (float): MJD origin when the axis is MJD.

    Returns:
        Plot x values aligned with ``times_jd``.
    """
    jd = np.asarray(times_jd, dtype=float)
    if jd.size == 0 or np.all(np.isfinite(jd)):
        return _jd_to_plot_x(jd, time_axis_mode, display_epoch)
    x: list = [None] * int(jd.size)
    finite = np.isfinite(jd)
    mapped = _jd_to_plot_x(jd[finite], time_axis_mode, display_epoch)
    if mapped is None:
        return x
    if np.isscalar(mapped):
        values = [mapped]
    elif isinstance(mapped, np.ndarray) and mapped.shape == ():
        values = [mapped.item()]
    else:
        values = list(mapped)
    cursor = 0
    for i, is_finite in enumerate(finite):
        if is_finite:
            x[i] = values[cursor]
            cursor += 1
    return x


def extend_folded_phase(phase: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Repeats the points near phase 0 and 1 to fill ``FOLDED_PHASE_RANGE``.

    Args:
        phase (numpy.ndarray): Phase in [0, 1).

    Returns:
        tuple: Extended phase, the index of each point in the input, and a mask that
        is True for the repeated points.
    """
    phase = np.asarray(phase, dtype=float)
    low, high = FOLDED_PHASE_RANGE
    index = np.arange(phase.size)
    after = index[phase < high - 1.0]
    before = index[phase >= low + 1.0]
    order = np.concatenate([index, after, before])
    shift = np.concatenate([np.zeros(phase.size), np.ones(after.size), -np.ones(before.size)])
    copy_mask = np.concatenate([np.zeros(phase.size, bool), np.ones(after.size + before.size, bool)])
    return phase[order] + shift, order, copy_mask


def _figure_folded(
    phase: np.ndarray,
    y: np.ndarray,
    err: np.ndarray | None,
    *,
    y_label: str,
    invert_y: bool,
    show_errors: bool,
    uirevision: str,
    labels,
    source_index: np.ndarray | None,
    default_name: str,
    selected_perm_indices=None,
    null_line: bool = False,
) -> go.Figure:
    """Builds a phase-folded photometry figure with per-label colours.

    The x axis shows ``FOLDED_PHASE_RANGE``; points near phase 0 and 1 are repeated
    (``extend_folded_phase``).

    Args:
        phase (numpy.ndarray): Phase in [0, 1).
        y (numpy.ndarray): Photometry.
        err (numpy.ndarray | None): Uncertainties.
        y_label (str): Y-axis label.
        invert_y (bool): Reverse the y-axis for magnitudes.
        show_errors (bool): Draw error bars when uncertainties exist.
        uirevision (str): Plotly ``uirevision``.
        labels: Optional per-point labels (same colouring as unfolded).
        source_index (numpy.ndarray | None): Permanent indices for clicks.
        default_name (str): Trace name for unlabelled points.
        selected_perm_indices: Permanent indices marked as selected.
        null_line (bool): Draw the residual null line.

    Returns:
        plotly.graph_objects.Figure: Folded plot.
    """
    y = np.asarray(y, dtype=float)
    src = np.arange(y.size, dtype=int) if source_index is None else np.asarray(source_index, dtype=int)
    phase_ext, order, copy_mask = extend_folded_phase(phase)
    fig = go.Figure()
    show_legend = _add_photometry_traces(
        fig,
        phase_ext,
        y[order],
        None if err is None else np.asarray(err, dtype=float)[order],
        labels=None if labels is None else np.asarray(labels, dtype=object)[order],
        source_index=src[order],
        show_errors=show_errors,
        default_name=default_name,
        copy_mask=copy_mask,
    )
    fig.update_xaxes(range=list(FOLDED_PHASE_RANGE))
    fig.update_layout(
        xaxis_title="Phase",
        yaxis_title=y_label,
        template="plotly_white",
        font=_PLOT_FONT,
        margin=_PLOT_MARGIN,
        uirevision=uirevision,
        clickmode="event+select",
        hovermode="closest",
    )
    _apply_label_legend(fig, show=show_legend)
    apply_time_xaxis_format(fig, phase_view=True, time_axis_mode=TIME_AXIS_MJD)
    _apply_y_axis_direction(fig, invert_y=invert_y)
    if null_line:
        fig.add_hline(
            y=0.0 if invert_y else 1.0,
            line_dash="dash",
            line_color="grey",
            line_width=1,
        )
    apply_selectedpoints_to_figure(fig, selected_perm_indices)
    return fig


def figure_raw_with_trend(
    times: np.ndarray | None,
    observed: np.ndarray | None,
    obs_err: np.ndarray | None,
    trend: np.ndarray | None,
    *,
    y_label: str,
    invert_y: bool,
    show_errors: bool,
    uirevision: str,
    knots: list[float] | None = None,
    knots_editable: bool = False,
    display_epoch: float = DEFAULT_EPOCH_JD,
    timescale: str | None = None,
    refposition: str | None = None,
    labels=None,
    source_index: np.ndarray | None = None,
    selected_perm_indices=None,
    time_axis_mode: str = TIME_AXIS_MJD,
    break_tolerance: float | None = None,
    extrema_jd: np.ndarray | None = None,
    extrema_y: np.ndarray | None = None,
    ref_extrema_jd: list[float] | np.ndarray | None = None,
    interval_payload: dict | None = None,
    show_intervals: bool = False,
    marked_interval_ids: list | None = None,
    horizontal_interval_select: bool = False,
    dragmode: str | None = None,
    phase: np.ndarray | None = None,
) -> go.Figure:
    """Builds the observed (plus optional trend) figure.

    ``times`` and ``knots`` remain absolute JD. The trend line is broken
    where consecutive times exceed ``break_tolerance``. When ``phase`` is
    given the figure is folded: photometry is drawn against phase with the
    same per-label colours, and the trend, knots, extrema, and interval
    overlays (all time-based) are omitted.

    Args:
        times (numpy.ndarray | None): Observation times (absolute JD).
        observed (numpy.ndarray | None): Observed photometry.
        obs_err (numpy.ndarray | None): Uncertainties, or ``None``.
        trend (numpy.ndarray | None): Fitted trend, or ``None``.
        y_label (str): Y-axis label.
        invert_y (bool): Invert the y-axis (magnitudes only).
        show_errors (bool): Draw error bars when uncertainties exist.
        uirevision (str): Plotly ``uirevision`` so zoom survives updates.
        knots (list[float] | None): Interior knot times (absolute JD).
        knots_editable (bool): Draw knots as draggable vertical shapes.
        display_epoch (float): MJD display origin.
        timescale (str | None): TIMESYS timescale for the axis suffix.
        refposition (str | None): TIMESYS refposition for the axis suffix.
        labels: Optional per-point group labels.
        source_index (numpy.ndarray | None): Permanent indices for clicks.
        selected_perm_indices: Permanent indices marked ``selected=1``.
        time_axis_mode (str): ``mjd`` or ``date``.
        break_tolerance (float | None): Fit gap (days); ``None`` does not
            insert extra line breaks.
        extrema_jd (numpy.ndarray | None): Rough-extremum times (absolute JD).
        extrema_y (numpy.ndarray | None): Overlay photometry at those times.
        ref_extrema_jd: Uploaded reference times (absolute JD); drawn as
            vertical lines, not photometry markers.
        interval_payload (dict | None): Intervals Store payload.
        show_intervals (bool): Draw interval bands when the payload has rows.
        marked_interval_ids (list | None): Interval ids marked for removal.
        horizontal_interval_select (bool): GP prep-style horizontal box
            select (``selectdirection='h'``) for interval control.
        dragmode (str | None): Plotly ``dragmode``. Omit to leave zoom/pan
            as the user left them.
        phase (numpy.ndarray | None): Phase in [0, 1) aligned with
            ``times``; switches the figure to the folded view.

    Returns:
        plotly.graph_objects.Figure: Working photometry plot.
    """
    axis = normalize_time_axis_mode(time_axis_mode)
    xaxis_title = time_axis_xaxis_title(axis, timescale, refposition)
    if times is None or observed is None:
        return empty_figure(
            xaxis_title=xaxis_title,
            yaxis_title=y_label,
            invert_y=invert_y,
            uirevision=uirevision,
            time_axis_mode=axis,
        )
    if phase is not None:
        return _figure_folded(
            np.asarray(phase, dtype=float),
            np.asarray(observed, dtype=float),
            obs_err,
            y_label=y_label,
            invert_y=invert_y,
            show_errors=show_errors,
            uirevision=uirevision,
            labels=labels,
            source_index=source_index,
            selected_perm_indices=selected_perm_indices,
            default_name="observed",
        )

    x_plot = _jd_to_plot_x(times, axis, display_epoch)
    y_obs = np.asarray(observed, dtype=float)
    fig = go.Figure()
    show_legend = _add_photometry_traces(
        fig,
        x_plot,
        y_obs,
        obs_err,
        labels=labels,
        source_index=source_index,
        show_errors=show_errors,
        default_name="observed",
        horizontal_box_select=horizontal_interval_select,
    )
    if trend is not None:
        t_trend, y_trend = trend_xy_with_gap_breaks(times, trend, break_tolerance)
        x_trend = _plot_x_keeping_nans(t_trend, axis, display_epoch)
        fig.add_trace(
            go.Scattergl(
                x=x_trend,
                y=y_trend,
                mode="lines",
                showlegend=False,
                name="trend",
                hoverinfo="skip",
                line=dict(color="#c92a2a", width=2),
            )
        )
    if (
        extrema_jd is not None
        and extrema_y is not None
        and int(np.asarray(extrema_jd).size) > 0
    ):
        # Last Scattergl trace so the marks sit on top of photometry and
        # the trend (SVG Scatter would render under WebGL observations).
        ext_jd = np.asarray(extrema_jd, dtype=float)
        ext_y = np.asarray(extrema_y, dtype=float)
        fig.add_trace(
            go.Scattergl(
                x=_jd_to_plot_x(ext_jd, axis, display_epoch),
                y=ext_y,
                mode="markers",
                showlegend=False,
                name="rough extrema",
                hovertemplate="MJD=%{customdata:.8f}<extra></extra>",
                customdata=ext_jd - float(display_epoch),
                marker=dict(EXTREMA_MARKER),
                hoverlabel=dict(bgcolor="white", font=dict(color="#000")),
                selected=dict(marker=dict(opacity=1.0)),
                unselected=dict(marker=dict(opacity=1.0)),
            )
        )
    shapes = knot_layout_shapes(
        knots,
        time_axis_mode=axis,
        display_epoch=display_epoch,
        editable=knots_editable,
    )
    if ref_extrema_jd is not None and int(np.asarray(ref_extrema_jd).size) > 0:
        shapes = list(shapes) + ref_extrema_layout_shapes(
            ref_extrema_jd,
            time_axis_mode=axis,
            display_epoch=display_epoch,
        )
    if show_intervals and interval_payload:
        from skvo_veb.utils.lc_processor.intervals import processor_interval_band_shapes

        shapes = list(shapes) + processor_interval_band_shapes(
            interval_payload,
            time_axis_mode=axis,
            display_epoch=display_epoch,
            marked_ids=marked_interval_ids,
        )
    layout = dict(
        xaxis_title=xaxis_title,
        yaxis_title=y_label,
        template="plotly_white",
        font=_PLOT_FONT,
        margin=_PLOT_MARGIN,
        uirevision=uirevision,
        shapes=shapes,
        clickmode="event+select",
        hovermode="closest",
    )
    if horizontal_interval_select:
        layout["selectdirection"] = "h"
    if dragmode in ("zoom", "select", "pan"):
        layout["dragmode"] = dragmode
    fig.update_layout(**layout)
    _apply_label_legend(fig, show=show_legend)
    apply_time_xaxis_format(fig, phase_view=False, time_axis_mode=axis)
    _apply_y_axis_direction(fig, invert_y=invert_y)
    if not horizontal_interval_select:
        apply_selectedpoints_to_figure(fig, selected_perm_indices)
    return fig


def figure_detrended(
    times: np.ndarray | None,
    residual: np.ndarray | None,
    residual_err: np.ndarray | None,
    *,
    y_label: str,
    invert_y: bool,
    show_errors: bool,
    uirevision: str,
    display_epoch: float = DEFAULT_EPOCH_JD,
    timescale: str | None = None,
    refposition: str | None = None,
    labels=None,
    source_index: np.ndarray | None = None,
    time_axis_mode: str = TIME_AXIS_MJD,
    x_range_jd: tuple[float, float] | None = None,
    phase: np.ndarray | None = None,
) -> go.Figure:
    """Builds the residual figure after Apply detrend.

    ``times`` remains absolute JD. A dashed null line sits at 0 in
    magnitude and at 1 in flux.

    Args:
        times (numpy.ndarray | None): Observation times (absolute JD).
        residual (numpy.ndarray | None): Detrended photometry.
        residual_err (numpy.ndarray | None): Residual uncertainties.
        y_label (str): Y-axis label.
        invert_y (bool): Invert the y-axis for magnitudes only.
        show_errors (bool): Draw error bars when uncertainties exist.
        uirevision (str): Plotly ``uirevision``.
        display_epoch (float): MJD display origin.
        timescale (str | None): TIMESYS timescale for the axis suffix.
        refposition (str | None): TIMESYS refposition for the axis suffix.
        labels: Optional per-point group labels.
        source_index (numpy.ndarray | None): Permanent indices for clicks.
        time_axis_mode (str): ``mjd`` or ``date``.
        x_range_jd (tuple | None): Absolute-JD axis limits (Use visible
            range). ``None`` leaves Plotly ``uirevision`` to keep zoom.
        phase (numpy.ndarray | None): Phase aligned with ``times``; draws
            the folded residual with the same per-label colours.

    Returns:
        plotly.graph_objects.Figure: Residual scatter, or an empty frame.
    """
    axis = normalize_time_axis_mode(time_axis_mode)
    xaxis_title = time_axis_xaxis_title(axis, timescale, refposition)
    if times is None or residual is None:
        return empty_figure(
            xaxis_title=xaxis_title,
            yaxis_title=y_label,
            invert_y=invert_y,
            uirevision=uirevision,
            time_axis_mode=axis,
        )

    if phase is not None:
        return _figure_folded(
            np.asarray(phase, dtype=float),
            np.asarray(residual, dtype=float),
            residual_err,
            y_label=y_label,
            invert_y=invert_y,
            show_errors=show_errors,
            uirevision=uirevision,
            labels=labels,
            source_index=source_index,
            default_name="detrended",
            null_line=True,
        )

    fig = go.Figure()
    show_legend = _add_photometry_traces(
        fig,
        _jd_to_plot_x(times, axis, display_epoch),
        np.asarray(residual, dtype=float),
        residual_err,
        labels=labels,
        source_index=source_index,
        show_errors=show_errors,
        default_name="detrended",
    )
    fig.update_layout(
        xaxis_title=xaxis_title,
        yaxis_title=y_label,
        template="plotly_white",
        font=_PLOT_FONT,
        margin=_PLOT_MARGIN,
        uirevision=uirevision,
        dragmode="zoom",
        hovermode="closest",
    )
    _apply_label_legend(fig, show=show_legend)
    apply_time_xaxis_format(fig, phase_view=False, time_axis_mode=axis)
    _apply_y_axis_direction(fig, invert_y=invert_y)
    fig.add_hline(
        y=0.0 if invert_y else 1.0,
        line_dash="dash",
        line_color="grey",
        line_width=1,
    )
    if x_range_jd is not None:
        x0, x1 = _jd_to_plot_x(
            np.asarray(x_range_jd, dtype=float), axis, display_epoch
        )
        fig.update_xaxes(range=[x0, x1], autorange=False)
    return fig
