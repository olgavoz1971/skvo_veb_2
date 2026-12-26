"""Coverage marks for the plugin list of Lightcurve Discovery.

The check itself is ``lc_discovery.coverage_check.coverage_at``; this module only
finds the position from the Target field and keeps the answer in a session store.
"""

from __future__ import annotations

import logging

from lc_discovery.coverage_check import coverage_at

from skvo_veb.utils.coord import parse_coord_to_skycoord
from skvo_veb.utils.lc_discovery_time_bounds import DiscoveryTimeBounds
from skvo_veb.utils.my_tools import PipeException
from skvo_veb.utils.name_resolver import get_name_resolver

logger = logging.getLogger(__name__)


def target_position(target: str | None) -> tuple[float, float, str]:
    """Finds the ICRS position of the Target field: coordinates, or a name resolved.

    Args:
        target (str, optional): Target field text.

    Returns:
        tuple: ``ra_deg``, ``dec_deg`` and the text to show (the target as typed).

    Raises:
        PipeException: When the field is empty or the name cannot be resolved.
    """
    text = str(target or '').strip()
    if not text:
        raise PipeException('Please enter a target name or coordinates.')
    try:
        coord = parse_coord_to_skycoord(text)
        return float(coord.ra.deg), float(coord.dec.deg), text
    except (ValueError, TypeError):
        pass
    resolve, _label = get_name_resolver()
    result = resolve(text)
    return float(result.ra_deg), float(result.dec_deg), text


def known_target_position(target: str | None, store: dict | None) -> tuple[float, float] | None:
    """The Target position known without asking the network, for the Sky map.

    Coordinates are read as typed. A name is not resolved: its position is known only when
    it is the Target of the last coverage check or query (the coverage store).

    Args:
        target (str, optional): Target field text.
        store (dict, optional): Value of the coverage store (``coverage_store``).

    Returns:
        tuple or None: ICRS RA and Dec, degrees; ``None`` when unknown.
    """
    text = str(target or '').strip()
    if not text:
        return None
    try:
        coord = parse_coord_to_skycoord(text)
        return float(coord.ra.deg), float(coord.dec.deg)
    except (ValueError, TypeError):
        pass
    store = store or {}
    if store.get('label') == text and store.get('ra_deg') is not None and store.get('dec_deg') is not None:
        return float(store['ra_deg']), float(store['dec_deg'])
    return None


def coverage_store(
    ra_deg: float, dec_deg: float, label: str, bounds: DiscoveryTimeBounds | None
) -> dict:
    """Checks every plugin and returns the JSON-safe store value.

    Args:
        ra_deg (float): ICRS right ascension, degrees.
        dec_deg (float): ICRS declination, degrees.
        label (str): What the position is, for the note above the list.
        bounds (DiscoveryTimeBounds, optional): The time limits of the form.

    Returns:
        dict: ``label``, ``ra_deg``, ``dec_deg``, ``time_start_mjd``, ``time_end_mjd`` and
        ``verdicts`` (``mission_id`` to ``[status, reason]``).
    """
    bounds = bounds or DiscoveryTimeBounds()
    verdicts = coverage_at(ra_deg, dec_deg, bounds.time_start_mjd, bounds.time_end_mjd)
    logger.info(
        'Discovery coverage check at ra=%.5f dec=%.5f time=%s..%s: %s',
        ra_deg, dec_deg, bounds.time_start_mjd, bounds.time_end_mjd,
        {key: value.status for key, value in verdicts.items()},
    )
    return {
        'label': label,
        'ra_deg': ra_deg,
        'dec_deg': dec_deg,
        'time_start_mjd': bounds.time_start_mjd,
        'time_end_mjd': bounds.time_end_mjd,
        'verdicts': {key: [value.status, value.reason] for key, value in verdicts.items()},
    }
