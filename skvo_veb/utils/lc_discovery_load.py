"""Fetch and convert Discovery catalogue lightcurves for interactive plotting.

Pipeline:

    lc_discovery.fetch(lc_key) → VOTable bytes
    VOLightCurve → volc_to_curvedash() → CurveDash
"""

from __future__ import annotations

import hashlib
import io
import logging
import uuid
from importlib.metadata import version as _package_version

from lc_discovery import fetch
from skvo_veb.utils.curve_dash import CurveDash
from skvo_veb.utils.ephemeris_origin import (
    record_ephemeris_origin,
    start_ephemeris_origin,
)
from skvo_veb.utils.lc_bridge import (
    ColumnChoice,
    choose_columns,
    drop_rows_empty_in_choice,
    volc_to_curvedash,
)
from skvo_veb.utils.lc_config import JD_TO_MJD
from skvo_veb.utils.lc_session_cache import get_lc_user_cache
from skvo_veb.utils.my_tools import PipeException, sanitize_filename
from volightcurve import VOLightCurve
from volightcurve.time_reference import time_offset_to_absolute_jd

logger = logging.getLogger(__name__)

_VOTABLE_CACHE_EXPIRE_SECONDS = 86400
# A light curve that another page hands over to Discovery has no archive to fetch it
# from again: its key names only the copy in the shared cache.
_HANDOVER_PREFIX = 'handover:'


def catalog_row_for_lc_key(row_data: list[dict] | None, lc_key: str | None) -> dict | None:
    """Returns the catalogue row matching ``lc_key``, if present.

    Args:
        row_data (list[dict], optional): Current AgGrid catalogue rows.
        lc_key (str, optional): Serialised provider fetch handle.

    Returns:
        dict | None: Matching row dict, or ``None`` when not found.
    """
    if not lc_key or not row_data:
        return None
    for row in row_data:
        if row.get('lc_key') == lc_key:
            return row
    return None


def mission_id_from_catalog_row(row: dict | None) -> str | None:
    """Returns the mission slug stamped on an AgGrid catalogue row.

    Args:
        row (dict, optional): Catalogue row.

    Returns:
        str or None: Mission slug when present.
    """
    if not row:
        return None
    mission_id = row.get("mission_id")
    if mission_id:
        return str(mission_id)
    return None


def discovery_export_basename(lcd: CurveDash) -> str:
    """Builds a safe download basename from ``CurveDash`` metadata.

    Args:
        lcd (CurveDash): Loaded discovery lightcurve.

    Returns:
        str: Sanitised filename stem without extension.
    """
    title = (lcd.title or 'lc_discovery').strip()
    return sanitize_filename(f'lc_discovery_{title}')


def _votable_cache_key(lc_key: str) -> str:
    """Builds the shared cache key of one fetched Discovery VOTable.

    The key holds the ``lc_discovery`` version, so a package update never
    serves a product issued by an older version.

    Args:
        lc_key (str): Serialised fetch handle from a catalogue row.

    Returns:
        str: Cache key string.
    """
    digest = hashlib.sha256(lc_key.encode('utf-8')).hexdigest()
    return f"lc_discovery_votable_{_package_version('lc-discovery')}_{digest}"


def handover_lc_key(handover_id: str) -> str | None:
    """Returns the ``lc_key`` of a handed-over light curve, or ``None`` for a bad id.

    Only a UUID is accepted, so a link cannot name any other cache entry.

    Args:
        handover_id (str): Id from the link to Discovery.

    Returns:
        str | None: Key for ``fetch_discovery_votable_bytes``.
    """
    try:
        return _HANDOVER_PREFIX + str(uuid.UUID(str(handover_id)))
    except ValueError:
        return None


def store_handover_votable(payload: bytes, row: dict) -> str:
    """Keeps a VOTable in the shared cache for Discovery, for 24 hours.

    Args:
        payload (bytes): VOTable of one light curve.
        row (dict): Catalogue fields of it for Discovery: ``object_name``,
            ``filter_name``, ``ra_deg`` and ``dec_deg``.

    Returns:
        str: Id for the link ``/lc_discovery?handover=<id>``.
    """
    handover_id = str(uuid.uuid4())
    cache_key = _votable_cache_key(handover_lc_key(handover_id))
    cache = get_lc_user_cache()
    cache.set(cache_key, bytes(payload), expire=_VOTABLE_CACHE_EXPIRE_SECONDS)
    cache.set(f'{cache_key}_row', dict(row), expire=_VOTABLE_CACHE_EXPIRE_SECONDS)
    logger.info('Discovery handover stored id=%s nbytes=%s', handover_id, len(payload))
    return handover_id


def handover_catalog_row(handover_id: str) -> dict:
    """Returns the catalogue row of a handed-over light curve, with its ``lc_key``.

    Args:
        handover_id (str): Id from the link to Discovery.

    Returns:
        dict: Row for ``curvedash_with_choice``.

    Raises:
        PipeException: When the id is not valid or the light curve has expired.
    """
    lc_key = handover_lc_key(handover_id)
    if lc_key is None:
        raise PipeException('The link to Discovery is damaged.')
    row = get_lc_user_cache().get(f'{_votable_cache_key(lc_key)}_row', default=None)
    if row is None:
        fetch_discovery_votable_bytes(lc_key)  # raises the message about the 24 hours
        row = {}
    return {**row, 'lc_key': lc_key}


def fetch_discovery_votable_bytes(
    lc_key: str,
    *,
    force_refresh: bool = False,
) -> bytes:
    """Returns the mission VOTable product, from the shared server cache when present.

    The bytes of public archive data are kept once on the server (not per
    browser tab), so a repeat retrieve, a switch of the photometry column or a
    full-VOTable download do not call the provider, and through it the archive,
    again. ``force_refresh`` bypasses the cache and replaces the entry.

    Args:
        lc_key (str): Serialised fetch handle from a catalogue row.
        force_refresh (bool): When true, bypass the server cache and any
            provider-side cache.

    Returns:
        bytes: VOTable payload.

    A handed-over light curve (``handover_lc_key``) is read from the cache only,
    also with ``force_refresh``: there is no archive to fetch it from again.

    Raises:
        PipeException: When the key is missing, fetch fails, or a handed-over
            light curve has expired.
    """
    if not lc_key:
        raise PipeException('Select a catalogue row before loading.')

    cache = get_lc_user_cache()
    cache_key = _votable_cache_key(lc_key)
    if lc_key.startswith(_HANDOVER_PREFIX):
        cached = cache.get(cache_key, default=None)
        if cached is None:
            raise PipeException(
                'This light curve is no longer on the server (it is kept for 24 hours). '
                'Open it again from the page where it was made.'
            )
        return cached
    if not force_refresh:
        cached = cache.get(cache_key, default=None)
        if cached is not None:
            logger.info(
                'Discovery VOTable bytes from server cache lc_key=%s nbytes=%s',
                lc_key[:32],
                len(cached),
            )
            return cached

    try:
        payload = fetch(lc_key, force_refresh=force_refresh)
    except ValueError as exc:
        raise PipeException(str(exc)) from exc
    cache.set(cache_key, payload, expire=_VOTABLE_CACHE_EXPIRE_SECONDS)
    logger.info(
        'Discovery VOTable bytes fetched lc_key=%s nbytes=%s force_refresh=%s',
        lc_key[:32],
        len(payload),
        force_refresh,
    )
    return payload


def fetch_discovery_volightcurve(
    lc_key: str,
    *,
    force_refresh: bool = False,
) -> VOLightCurve:
    """Fetches a mission lightcurve at the VO layer (no ``CurveDash``).

    Args:
        lc_key (str): Serialised fetch handle from a catalogue row.
        force_refresh (bool): When true, bypass any provider-side cache.

    Returns:
        VOLightCurve: VO-standard lightcurve parsed from ``fetch`` bytes.

    Raises:
        PipeException: When the key is missing or fetch fails.
    """
    payload = fetch_discovery_votable_bytes(lc_key, force_refresh=force_refresh)
    volc = VOLightCurve(io.BytesIO(payload))
    logger.info(
        'Discovery VOLightCurve lc_key=%s n_points=%s',
        lc_key[:32],
        len(volc),
    )
    return volc


def _volc_filename_from_catalog_row(catalog_row: dict) -> str:
    """Builds a bridge filename stem from standard catalogue display columns.

    Args:
        catalog_row (dict): One AgGrid catalogue row dict.

    Returns:
        str: Filename ending in ``.vot`` for ``volc_to_curvedash``.
    """
    object_name = str(catalog_row.get('object_name') or 'object')
    filter_name = str(catalog_row.get('filter_name') or '').strip()
    name_parts = [object_name, filter_name] if filter_name else [object_name]
    return sanitize_filename('_'.join(name_parts)) + '.vot'


def apply_catalog_folding_hints(lcd: CurveDash, catalog_row: dict) -> None:
    """Applies optional standard catalogue folding hints onto ``CurveDash``.

    Uses schema columns documented in ``docs/mission_lightcurve_providers.md``
    (§5.2): ``period`` (days) and ``epoch`` (full JD).

    Args:
        lcd (CurveDash): Target instance to mutate in place.
        catalog_row (dict): Catalogue row dict from search results.
    """
    period = catalog_row.get('period')
    epoch = catalog_row.get('epoch')
    if period is not None:
        lcd.period = float(period)
        lcd.period_unit = 'd'
    if epoch is not None:
        lcd.epoch = time_offset_to_absolute_jd(float(epoch), JD_TO_MJD)
    mission = catalog_row.get('mission_id') or 'the mission'
    note = f'From the search catalogue of {mission} (lc_discovery).'
    record_ephemeris_origin(
        lcd,
        period_note=note if period is not None else None,
        epoch_note=note if epoch is not None else None,
        epoch_converted=False,
    )


def curvedash_with_choice(
    catalog_row: dict,
    *,
    force_refresh: bool = False,
    photometry: str | None = None,
    time: str | None = None,
    label: str | None = None,
    error: str | None = None,
) -> tuple[CurveDash, ColumnChoice]:
    """Fetches one catalogue row and builds ``CurveDash`` on the chosen columns.

    The columns come from ``choose_columns``, the same rule as the upload pages.
    Rows empty in the chosen time or photometry are dropped and counted
    (``drop_rows_empty_in_choice``); the readiness report on the curve carries the
    counts, so the page can say so.

    Args:
        catalog_row (dict): One AgGrid catalogue row dict with ``lc_key``.
        force_refresh (bool): When true, bypass any provider-side cache.
        photometry (str, optional): Photometry column picked by the user.
        time (str, optional): Time column picked by the user.
        label (str, optional): Label column picked by the user, or ``NO_LABEL``.
        error (str, optional): Suggested error column accepted by the user.

    Returns:
        tuple: ``(lcd, choice)``: the lightcurve and the ``ColumnChoice`` used.

    Raises:
        PipeException: When the row is incomplete, fetch fails, no row is left, or
            a picked column is not a candidate.
    """
    lc_key = catalog_row.get('lc_key')
    if not lc_key:
        raise PipeException('Catalogue row is missing lc_key.')

    volc = fetch_discovery_volightcurve(
        lc_key,
        force_refresh=force_refresh,
    )
    try:
        choice = choose_columns(volc, photometry=photometry, time=time, label=label, error=error)
    except ValueError as exc:
        raise PipeException(str(exc)) from exc
    drop_rows_empty_in_choice(volc, choice)
    lcd = volc_to_curvedash(
        volc,
        _volc_filename_from_catalog_row(catalog_row),
        choice=choice,
    )
    start_ephemeris_origin(lcd)
    apply_catalog_folding_hints(lcd, catalog_row)
    return lcd, choice


def curvedash_from_catalog_row(
    catalog_row: dict,
    *,
    force_refresh: bool = False,
) -> CurveDash:
    """Fetches and converts one catalogue row to ``CurveDash`` (default column).

    Args:
        catalog_row (dict): One AgGrid catalogue row dict with ``lc_key``.
        force_refresh (bool): When true, bypass any provider-side cache.

    Returns:
        CurveDash: Application lightcurve ready for plotting.

    Raises:
        PipeException: When the row is incomplete or fetch fails.
    """
    lcd, _choice = curvedash_with_choice(
        catalog_row,
        force_refresh=force_refresh,
    )
    return lcd


def load_discovery_lightcurve(
    mission_id: str,
    lc_key: str,
    *,
    object_name: str | None = None,
    filter_name: str | None = None,
    period_days: float | None = None,
    epoch_mjd: float | None = None,
    force_refresh: bool = False,
) -> CurveDash:
    """Fetches a catalogue lightcurve when only ``lc_key`` fields are available.

    Prefer :func:`curvedash_from_catalog_row` when the full catalogue row dict
    is available. This wrapper rebuilds a minimal row dict for compatibility.

    Args:
        mission_id (str): Selected mission slug from the UI (cross-check only).
        lc_key (str): Serialised fetch handle from a catalogue row.
        object_name (str, optional): Catalogue object label for titling.
        filter_name (str, optional): Filter or band label for titling.
        period_days (float, optional): Catalogue period in days, when known.
        epoch_mjd (float, optional): Catalogue folding epoch in MJD, when known.
        force_refresh (bool): When true, bypass any provider-side cache.

    Returns:
        CurveDash: Deserialisable lightcurve ready for session storage.

    Raises:
        PipeException: When the mission, key, or fetch fails validation.
    """
    if not mission_id:
        raise PipeException('Select a mission before loading a lightcurve.')
    if not lc_key:
        raise PipeException('Select a catalogue row before loading.')

    catalog_row = {
        'lc_key': lc_key,
        'object_name': object_name,
        'filter_name': filter_name,
        'mission_id': mission_id,
    }
    if period_days is not None:
        catalog_row['period'] = period_days
    if epoch_mjd is not None:
        catalog_row['epoch'] = epoch_mjd

    return curvedash_from_catalog_row(catalog_row, force_refresh=force_refresh)
