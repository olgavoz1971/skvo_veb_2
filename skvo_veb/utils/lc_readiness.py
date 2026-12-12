"""Readiness report for a freshly ingested lightcurve (Ticket 34).

Collects, as plain JSON-safe data, what the file left undeclared or malformed:
time system gaps, unit findings, calibration gaps for mag-flux conversion, and the
suggested values for exactly those gaps. Nothing is applied here; the UI shows the
report and the user decides.
"""

from __future__ import annotations

import logging

from volightcurve import VOLightCurve
from volightcurve.suggestions import SUGGESTION_REASONS, suggestions_for_missing

logger = logging.getLogger(__name__)

READINESS_KEY_TIME = "time_problems"
READINESS_KEY_UNITS = "unit_findings"
READINESS_KEY_CONVERSION = "conversion_problems"
READINESS_KEY_SUGGESTIONS = "suggestions"
READINESS_KEY_ROWS_WITHOUT_TIME = "rows_without_time"
READINESS_KEY_ROWS_WITHOUT_PHOTOMETRY = "rows_without_photometry"
READINESS_KEY_ROWS_SKIPPED_COLUMNS = "rows_skipped_columns"

# Set by ``lc_bridge.drop_rows_empty_in_choice`` on an uploaded VOLightCurve.
_ROWS_WITHOUT_TIME_ATTR = "skvo_rows_without_time"
_ROWS_WITHOUT_PHOTOMETRY_ATTR = "skvo_rows_without_photometry"
# Set by ``lc_bridge.drop_rows_empty_in_choice``: ``{"time": ..., "photometry": ...}``,
# the chosen columns the counts above refer to.
_ROWS_SKIPPED_COLUMNS_ATTR = "skvo_rows_skipped_columns"


def readiness_report(volc: VOLightCurve, phot_col: str | None = None) -> dict:
    """Builds the readiness report of a parsed lightcurve. Changes nothing.

    Args:
        volc (VOLightCurve): Parsed lightcurve.
        phot_col (str, optional): Photometry column in use. When given, the conversion
            check and the suggestions cover only that column.

    Returns:
        dict: JSON-safe report with ``time_problems`` (list of sentences),
            ``unit_findings`` (key to list of sentences), ``conversion_problems``
            (list of sentences for ``phot_col``, empty without it), ``suggestions``
            (``time_system`` and ``calibration`` values with a ``reasons`` map),
            ``rows_without_time`` and ``rows_without_photometry`` (rows dropped at
            upload for an empty chosen time or photometry column),
            and ``rows_skipped_columns`` (``{"time": ..., "photometry": ...}`` when
            the counts refer to chosen columns, else empty).
            Empty parts are empty containers or 0, so the report is always complete.
    """
    unit_findings: dict[str, list[str]] = {}
    for key, report in volc.check_units().items():
        unit_findings[key] = [*report.errors, *report.notes]

    conversion = volc.conversion_problems(phot_col) if phot_col else []

    suggestions = suggestions_for_missing(volc)
    if phot_col and "calibration" in suggestions:
        own = suggestions["calibration"].get(phot_col)
        if own:
            suggestions["calibration"] = {phot_col: own}
        else:
            suggestions.pop("calibration")
    if suggestions:
        suggestions["reasons"] = dict(SUGGESTION_REASONS)

    return {
        READINESS_KEY_TIME: volc.time_problems(),
        READINESS_KEY_UNITS: unit_findings,
        READINESS_KEY_CONVERSION: conversion,
        READINESS_KEY_SUGGESTIONS: suggestions,
        READINESS_KEY_ROWS_WITHOUT_TIME: int(getattr(volc, _ROWS_WITHOUT_TIME_ATTR, 0) or 0),
        READINESS_KEY_ROWS_WITHOUT_PHOTOMETRY: int(
            getattr(volc, _ROWS_WITHOUT_PHOTOMETRY_ATTR, 0) or 0
        ),
        READINESS_KEY_ROWS_SKIPPED_COLUMNS: dict(
            getattr(volc, _ROWS_SKIPPED_COLUMNS_ATTR, None) or {}
        ),
    }


def rows_skipped_message(report: dict | None) -> str | None:
    """Says how many rows were skipped for an empty chosen time or photometry.

    Args:
        report (dict, optional): Result of :func:`readiness_report`.

    Returns:
        str or None: One or two sentences, or ``None`` when no row was skipped.
    """
    if not report:
        return None
    sentences = []
    columns = report.get(READINESS_KEY_ROWS_SKIPPED_COLUMNS) or {}
    for key, what in (
        (
            READINESS_KEY_ROWS_WITHOUT_TIME,
            f"a value in {columns['time']}" if columns.get("time") else "an observation time",
        ),
        (
            READINESS_KEY_ROWS_WITHOUT_PHOTOMETRY,
            f"a value in {columns['photometry']}"
            if columns.get("photometry") else "any flux or magnitude",
        ),
    ):
        skipped = int(report.get(key) or 0)
        if skipped:
            rows, verb = ("row", "was") if skipped == 1 else ("rows", "were")
            sentences.append(f"{skipped} {rows} without {what} {verb} skipped.")
    return " ".join(sentences) or None


def readiness_message(report: dict | None) -> str | None:
    """Turns a readiness report into a very short user-facing message.

    The details stay in the report; the user sees only that something is missing and
    where suggested values can be reviewed and applied.

    Args:
        report (dict, optional): Result of :func:`readiness_report`.

    Returns:
        str or None: The message, or ``None`` when nothing was skipped or is missing.
    """
    if not report:
        return None
    sentences = [rows_skipped_message(report) or ""]
    missing = (
        report.get(READINESS_KEY_TIME)
        or report.get(READINESS_KEY_UNITS)
        or report.get(READINESS_KEY_CONVERSION)
    )
    if missing:
        sentences.append(
            "Some metadata is missing. Open Calibration to review it and apply suggested values."
        )
    return " ".join(part for part in sentences if part) or None
