"""Shared column choice controls: photometry, time and label column of a lightcurve.

Every lightcurve page offers the same three selects, filled from
``lc_bridge.choose_columns``, plus a line naming the error column of the chosen
photometry: paired in the file, calculated by volightcurve, or none and why. When
volightcurve suggests an error column from its name, a button accepts it. Under the
photometry select, a line says which calibration is used when the column has several
or one that cannot be used (``lc_bridge.calibration_message``), with a "?" that explains
the choice; pages fill it whenever they build the curve. Ids are prefixed
so several pages can host the controls.
Callbacks stay page-owned.
"""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import html

from skvo_veb.utils.lc_bridge import (
    DERIVED_ERROR_LARGE_MAG,
    NO_ERROR_PAIRED,
    NO_LABEL,
    TIME_CHOSEN,
    ColumnChoice,
)

# Select value meaning "no label column" (an empty option value is avoided).
NO_LABEL_OPTION = "__no_label__"

COLUMN_CHOICE_SUFFIXES: dict[str, str] = {
    "photometry": "photometry-column",
    "time": "time-column",
    "label": "label-column",
    "error": "error-column",
    "accept_error": "accept-error-column",
    "calibration": "calibration-note",
}

CALIBRATION_HELP = (
    "A calibration turns the photometry into magnitudes or Jy. A file may give one column "
    "several. The app uses the one the file marks as main (ucd=\"phot;meta.main\" on its "
    "PHOTCAL group), else the first in the file; to use another, move that mark. "
    "LinearFlux calibrations cannot be used yet."
)

# Number of values in ``column_choice_outputs``.
N_COLUMN_CHOICE_OUTPUTS = 8

_HIDDEN = {"display": "none"}


def column_choice_ids(prefix: str) -> dict[str, str]:
    """Returns the component ids of the column choice controls of one page.

    Args:
        prefix (str): Page id prefix, for example ``lc-processor``.

    Returns:
        dict: Keys ``photometry``, ``time``, ``label`` (selects), ``error`` (text),
        ``accept_error`` (button) and ``calibration`` (text).
    """
    return {key: f"{prefix}-{suffix}" for key, suffix in COLUMN_CHOICE_SUFFIXES.items()}


def column_choice_controls(
    prefix: str,
    *,
    label_class: str = "lcp-section-label",
    label_style: dict | None = None,
) -> html.Div:
    """Builds the three column selects, the error-column line and the accept button.

    Args:
        prefix (str): Page id prefix.
        label_class (str): CSS class of the field labels.
        label_style (dict, optional): Inline style of the field labels.

    Returns:
        dash.html.Div: The controls, empty until a file is loaded.
    """
    ids = column_choice_ids(prefix)
    children = []
    for key, title in (("photometry", "Photometry"), ("time", "Time"), ("label", "Label")):
        children.append(
            html.Label(title, htmlFor=ids[key], className=label_class, style=label_style)
        )
        children.append(dbc.Select(id=ids[key], options=[], value=None, size="sm"))
        if key == "photometry":
            help_id = f"{prefix}-calibration-help"
            children.append(
                html.Div(
                    [
                        html.Span("Calibration", className="small text-muted"),
                        html.Strong(
                            "?", id=help_id, role="button", tabIndex=0, className="lcp-help-btn",
                            **{"aria-label": "Help: Calibration"},
                        ),
                        html.Div(id=ids["calibration"], className="small text-warning"),
                    ],
                    className="mt-1",
                    style={"display": "flex", "alignItems": "center", "gap": "0.4rem"},
                )
            )
            children.append(
                dbc.Popover(
                    [dbc.PopoverHeader("Calibration"), dbc.PopoverBody(CALIBRATION_HELP)],
                    target=help_id, trigger="legacy", placement="bottom",
                    className="lcp-help-popover",
                )
            )
    children.append(html.Div(id=ids["error"], className="small text-muted mt-1"))
    children.append(
        dbc.Button(
            "Use the suggested error column",
            id=ids["accept_error"],
            size="sm",
            color="secondary",
            outline=True,
            className="mt-1",
            style=_HIDDEN,
        )
    )
    return html.Div(children)


def photometry_options(candidates: list[dict] | None) -> list[dict]:
    """Builds select options for photometry candidates (``list_photometry_candidates``).

    Args:
        candidates (list of dict, optional): Candidate dicts.

    Returns:
        list of dict: Options labelled with the column name, its plain meaning, unit and filter.
    """
    options = []
    for cand in candidates or []:
        details = [part for part in (cand.get("unit"), cand.get("filter")) if part]
        text = cand["column"]
        if cand.get("meaning"):
            text = f"{text}: {cand['meaning']}"
        if details:
            text = f"{text} ({', '.join(details)})"
        options.append({"label": text, "value": cand["column"]})
    return options


def column_choice_payload(choice: ColumnChoice) -> dict:
    """Turns a column choice into JSON-safe data for a store or the session cache.

    Args:
        choice (ColumnChoice): Result of ``choose_columns``.

    Returns:
        dict: Chosen columns, the time reason and the candidate lists.
    """
    return {
        "photometry": choice.photometry,
        "error": choice.error,
        "time": choice.time,
        "time_reason": choice.time_reason,
        "label": choice.label,
        "photometry_candidates": list(choice.photometry_candidates),
        "time_candidates": list(choice.time_candidates),
        "label_candidates": list(choice.label_candidates),
        "error_derived": choice.error_derived,
        "error_missing": choice.error_missing,
        "error_large_rows": choice.error_large_rows,
        "error_suggested": choice.error_suggested,
        "error_accepted": choice.error_accepted,
    }


def label_select_value(label: str | None) -> str:
    """Maps a label column (``None`` for none) to the label select value."""
    return label if label else NO_LABEL_OPTION


def label_request(select_value: str | None) -> str | None:
    """Maps the label select value to the ``choose_columns`` argument.

    Args:
        select_value (str, optional): Current label select value.

    Returns:
        str or None: ``NO_LABEL`` for "none", the column, or ``None`` (default).
    """
    if select_value == NO_LABEL_OPTION:
        return NO_LABEL
    return select_value or None


def column_choice_outputs(payload: dict | None) -> tuple:
    """Fills the controls from a stored column choice.

    Args:
        payload (dict, optional): ``column_choice_payload`` data; ``None`` empties
            the controls.

    Returns:
        tuple: Photometry options and value, time options and value, label options
        and value, error-column text, style of the accept button (hidden without a
        suggestion).
    """
    if not payload:
        return [], None, [], None, [], None, "", _HIDDEN
    time_options = [{"label": name, "value": name} for name in payload["time_candidates"]]
    label_options = [{"label": name, "value": name} for name in payload["label_candidates"]]
    label_options.append({"label": "none", "value": NO_LABEL_OPTION})
    error_text = error_line(payload)
    return (
        photometry_options(payload["photometry_candidates"]),
        payload["photometry"],
        time_options,
        payload["time"],
        label_options,
        label_select_value(payload.get("label")),
        error_text,
        {} if payload.get("error_suggested") else _HIDDEN,
    )


def error_line(payload: dict) -> str:
    """Says which error column the chosen photometry has, and how it was obtained.

    Args:
        payload (dict): ``column_choice_payload`` data.

    Returns:
        str: ``Error column: ...``: the paired column; a calculated column with the
        first sentence of its description and the rows where it is large; a suggested
        column the user accepted; or none, with the reason and the suggestion, if any.
    """
    error = payload.get("error")
    if not error:
        text = f"Error column: none. {payload.get('error_missing') or NO_ERROR_PAIRED}"
        if payload.get("error_suggested"):
            text += f" Suggested from the column names: {payload['error_suggested']}."
        return text
    if payload.get("error_accepted"):
        return (
            f"Error column: {error}, suggested from its name and accepted by you. "
            "The file does not say that it belongs to this photometry."
        )
    derived = payload.get("error_derived")
    if not derived:
        return f"Error column: {error}"
    first_sentence = derived.split(". ")[0].rstrip(".") + "."
    text = f"Error column: {error}, calculated (the file has none). {first_sentence}"
    large = int(payload.get("error_large_rows") or 0)
    if large:
        text += (
            f" {large} {'rows have' if large != 1 else 'row has'} an error above "
            f"{DERIVED_ERROR_LARGE_MAG:g} mag (signal-to-noise below about 5), where the "
            "first-order value means little."
        )
    return text


def column_request(changed: str, photometry, time, label, stored: dict) -> tuple | None:
    """Works out the columns to read after a column select changed.

    A new photometry column brings its own linked time column; a new time or label
    keeps the rest. A time column the user picked earlier is kept. An accepted error
    column is kept until the photometry changes.

    Args:
        changed (str): ``photometry``, ``time`` or ``label``: the select that changed, or
            ``accept_error``: the button was pressed.
        photometry (str, optional): Photometry select value.
        time (str, optional): Time select value.
        label (str, optional): Label select value.
        stored (dict): Current ``column_choice_payload``.

    Returns:
        tuple or None: ``(photometry, time, label, error)`` for ``choose_columns``, or
        ``None`` when the selects show the current choice (nothing to do, for
        example right after the selects were restored on a page reload).
    """
    kept_time = stored["time"] if stored.get("time_reason") == TIME_CHOSEN else None
    if changed == "accept_error":
        suggested = stored.get("error_suggested")
        if not suggested:
            return None
        return stored["photometry"], kept_time, label_request(label), suggested
    if (photometry, time, label) == (
        stored["photometry"], stored["time"], label_select_value(stored.get("label"))
    ):
        return None
    if changed == "photometry":
        return photometry, kept_time, label_request(label), None
    kept_error = stored["error"] if stored.get("error_accepted") else None
    if changed == "time":
        return stored["photometry"], time, label_request(label), kept_error
    return stored["photometry"], kept_time, label_request(label), kept_error


def changed_control(prefix: str, triggered_id) -> str | None:
    """Names the column control a callback was triggered by.

    Args:
        prefix (str): Page id prefix.
        triggered_id: ``dash.ctx.triggered_id``.

    Returns:
        str or None: ``photometry``, ``time``, ``label`` or ``accept_error``; ``None`` for
        another trigger.
    """
    for key, component_id in column_choice_ids(prefix).items():
        if key != "error" and component_id == triggered_id:
            return key
    return None
