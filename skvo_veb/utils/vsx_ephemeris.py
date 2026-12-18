"""Period and epoch of the loaded light curve's star from the AAVSO VSX index.

On demand only (the "Get ephemeris from VSX" button of Lightcurve Discovery). The star is
looked up by name first and checked against the light curve position; when the name is
unknown to VSX or gives a star elsewhere, VSX is searched around the position. Only one star
is accepted: several stars in the radius is an error that lists them.

The VSX epoch is a bare Julian Date: the VSX API gives no time-system label (the VSX detail
page labels it HJD; see ``lc_discovery.vsx``). It is not converted to the light curve's time
system; the message says so.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone

import requests
from lc_discovery.vsx import (
    VsxNotResolvedError,
    VsxObject,
    resolve_vsx,
    search_vsx_cone,
    vsx_separation_arcsec,
)

from skvo_veb.utils.ephemeris_origin import record_ephemeris_origin
from skvo_veb.utils.lc_config import DEFAULT_EPOCH_JD
from skvo_veb.utils.my_tools import PipeException

logger = logging.getLogger(__name__)

# VSX positions are J2000 without proper motion; light-curve positions may be at another
# epoch (Gaia: 2016.0). 10 arcsec allows about 0.6 arcsec/yr over 16 years.
VSX_MATCH_RADIUS_ARCSEC = 10.0

METADATA_KEY_EPHEMERIS_SOURCE = "ephemeris_source"


@dataclass(frozen=True)
class VsxStarMatch:
    """The VSX star chosen for a light curve.

    Attributes:
        star: The VSX record.
        separation_arcsec: Distance from the light curve position, arcsec; ``None`` when
            the light curve has no position.
        found_by: ``"name"`` or ``"position"``.
        notes: What was tried before (for the message).
    """

    star: VsxObject
    separation_arcsec: float | None
    found_by: str
    notes: list[str] = field(default_factory=list)


def find_vsx_star(
    name: str | None,
    ra_deg: float | None,
    dec_deg: float | None,
    *,
    radius_arcsec: float = VSX_MATCH_RADIUS_ARCSEC,
    resolve=resolve_vsx,
    cone=search_vsx_cone,
) -> VsxStarMatch:
    """Finds the VSX star of a light curve: by name, else by position.

    Args:
        name: Object name of the light curve, if any.
        ra_deg: Light curve right ascension, degrees, if known.
        dec_deg: Light curve declination, degrees, if known.
        radius_arcsec: Largest accepted distance from the light curve position.
        resolve: Name lookup (``lc_discovery.vsx.resolve_vsx``; replaceable in tests).
        cone: Position search (``lc_discovery.vsx.search_vsx_cone``; replaceable in tests).

    Returns:
        VsxStarMatch: The chosen star.

    Raises:
        PipeException: When VSX does not answer, or no single star is found.
    """
    has_position = ra_deg is not None and dec_deg is not None
    notes: list[str] = []
    name = (name or "").strip()
    if name:
        try:
            star = resolve(name)
        except VsxNotResolvedError:
            star = None
            notes.append(f"VSX does not know the name {name!r}.")
        except (requests.RequestException, ValueError) as exc:
            raise PipeException(f"VSX did not answer for {name!r}: {exc}") from exc
        if star is not None:
            if not has_position:
                notes.append(
                    "The light curve has no position, so the VSX star was not checked against it."
                )
                return VsxStarMatch(star, None, "name", notes)
            separation = vsx_separation_arcsec(ra_deg, dec_deg, star)
            if separation <= radius_arcsec:
                return VsxStarMatch(star, separation, "name", notes)
            notes.append(
                f"VSX {star.name} is {separation:.1f}″ from the light curve position "
                f"(more than {radius_arcsec:g}″); not used."
            )
    if not has_position:
        raise PipeException(" ".join(notes + ["The light curve has no position to search VSX around."]))
    try:
        matches = cone(ra_deg, dec_deg, radius_arcsec)
    except (requests.RequestException, ValueError) as exc:
        raise PipeException(f"VSX did not answer the position search: {exc}") from exc
    if len(matches) == 1:
        return VsxStarMatch(matches[0].star, matches[0].separation_arcsec, "position", notes)
    where = f"within {radius_arcsec:g}″ of RA {ra_deg:.5f}, Dec {dec_deg:.5f}"
    if not matches:
        raise PipeException(" ".join(notes + [f"No VSX star {where}."]))
    listed = ", ".join(f"{m.star.name} ({m.separation_arcsec:.1f}″)" for m in matches)
    raise PipeException(
        " ".join(notes + [f"Several VSX stars {where}: {listed}. Not choosing one."])
    )


def _epoch_is_set(epoch) -> bool:
    """Tells whether a CurveDash epoch is a real value (not missing or the default)."""
    return epoch is not None and float(epoch) != float(DEFAULT_EPOCH_JD)


def apply_vsx_ephemeris(lcd, match: VsxStarMatch) -> dict:
    """Puts the VSX period and epoch on the light curve, replacing what it had.

    Only the values VSX gives are set; the other one is kept. The source is recorded under
    ``metadata["ephemeris_source"]``.

    Args:
        lcd: ``CurveDash`` instance (changed in place).
        match: Result of ``find_vsx_star``.

    Returns:
        dict: ``period``, ``epoch`` (the new values or ``None`` when VSX had none) and
        ``old_period``, ``old_epoch`` (what was replaced, ``None`` when nothing).

    Raises:
        PipeException: When VSX gives neither a period nor an epoch for the star.
    """
    star = match.star
    if star.period_days is None and star.epoch_jd is None:
        raise PipeException(
            f"VSX {star.name} (OID {star.oid}) has no period and no epoch. {star.detail_url}"
        )
    old_period = lcd.period if lcd.period else None
    old_epoch = lcd.epoch if _epoch_is_set(lcd.epoch) else None
    if star.period_days is not None:
        lcd.period = float(star.period_days)
        lcd.period_unit = "d"
    if star.epoch_jd is not None:
        lcd.epoch = float(star.epoch_jd)
    lcd.metadata[METADATA_KEY_EPHEMERIS_SOURCE] = {
        "source": "AAVSO VSX",
        "vsx_name": star.name,
        "vsx_oid": star.oid,
        "detail_url": star.detail_url,
        "found_by": match.found_by,
        "separation_arcsec": match.separation_arcsec,
        "period_days": star.period_days,
        "epoch_jd": star.epoch_jd,
        "epoch_time_system": "not stated by the VSX API (the VSX page labels it HJD); not converted",
        "retrieved_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    vsx_note = (
        f"From AAVSO VSX: {star.name} (OID {star.oid}), {star.detail_url}, read "
        f"{lcd.metadata[METADATA_KEY_EPHEMERIS_SOURCE]['retrieved_utc']}."
    )
    record_ephemeris_origin(
        lcd,
        period_note=vsx_note if star.period_days is not None else None,
        epoch_note=(
            f"{vsx_note} VSX states no time system for it (its page labels it HJD)."
            if star.epoch_jd is not None else None
        ),
        epoch_converted=False,
    )
    lcd.recalc_phase()
    return {
        "period": star.period_days,
        "epoch": star.epoch_jd,
        "old_period": old_period,
        "old_epoch": old_epoch,
    }


def forget_vsx_source_if_changed(lcd) -> None:
    """Drops the VSX source record when period or epoch no longer are the VSX values.

    Args:
        lcd: ``CurveDash`` instance (changed in place).
    """
    source = (lcd.metadata or {}).get(METADATA_KEY_EPHEMERIS_SOURCE)
    if not source:
        return
    period, epoch = source.get("period_days"), source.get("epoch_jd")
    same_period = period is None or (lcd.period is not None and abs(lcd.period - period) < 1e-12)
    same_epoch = epoch is None or (lcd.epoch is not None and abs(lcd.epoch - epoch) < 1e-6)
    if not (same_period and same_epoch):
        lcd.metadata.pop(METADATA_KEY_EPHEMERIS_SOURCE, None)


def vsx_ephemeris_message(match: VsxStarMatch, applied: dict, time_system: str) -> str:
    """Builds the message shown after the VSX values were applied.

    Args:
        match: The chosen star.
        applied: Return value of ``apply_vsx_ephemeris``.
        time_system: The light curve's time system in words (for example ``TCB, BARYCENTER``).

    Returns:
        str: One paragraph for the page alert.
    """
    star = match.star
    found = (
        f"found by name, {match.separation_arcsec:.1f}″ from the light curve position"
        if match.found_by == "name" and match.separation_arcsec is not None
        else "found by name"
        if match.found_by == "name"
        else f"found by position, {match.separation_arcsec:.1f}″ away"
    )
    parts = [f"VSX {star.name} (OID {star.oid}, {star.variability_type or 'type not given'}; {found})."]
    parts.extend(match.notes)
    if applied["period"] is not None:
        parts.append(f"Period {applied['period']} d.")
    else:
        parts.append("VSX gives no period; the period was kept.")
    if applied["epoch"] is not None:
        parts.append(
            f"Epoch JD {applied['epoch']}: VSX gives no time system (its page labels it HJD); "
            f"not converted to this light curve's time system ({time_system}). "
            "VSX epochs are a maximum for pulsating stars and a minimum for eclipsing binaries."
        )
    else:
        parts.append("VSX gives no epoch; the epoch was kept.")
    replaced = []
    if applied["period"] is not None and applied["old_period"] is not None:
        replaced.append(f"period {applied['old_period']} d")
    if applied["epoch"] is not None and applied["old_epoch"] is not None:
        replaced.append(f"epoch JD {applied['old_epoch']}")
    if replaced:
        parts.append("Replaced " + " and ".join(replaced) + ".")
    return " ".join(parts)
