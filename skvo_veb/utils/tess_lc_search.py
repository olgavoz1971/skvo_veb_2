import logging
import re

import lightkurve as lk
import pandas as pd
from astropy.coordinates import SkyCoord
from astropy.table import Table
import astropy.units as u

from lc_discovery.providers.tess.mast_timeout import call_with_timeout
from skvo_veb.utils import tess_cache as cache
from skvo_veb.utils.my_tools import PipeException

logger = logging.getLogger(__name__)

CACHE_PREFIX = 'lc_search_metadata'
LOOKUP_CACHE_PREFIX = 'lc_native_id_lookup'


def parse_native_id_from_target(target: str) -> str | None:
    """
    Parse a native mission identifier directly from a user target string.

    Examples: ``TIC 159717514`` -> ``TIC:159717514``, bare numeric TIC id, ``KIC 123`` -> ``KIC:123``.
    """
    if not target:
        return None
    text = str(target).strip()

    for pattern, prefix in (
        (r'(?i)^TIC\s*(\d+)\s*$', 'TIC'),
        (r'(?i)^KIC\s*(\d+)\s*$', 'KIC'),
        (r'(?i)^EPIC\s*(\d+)\s*$', 'EPIC'),
    ):
        match = re.match(pattern, text)
        if match:
            return f'{prefix}:{match.group(1)}'

    if re.fullmatch(r'\d{6,}', text):
        return f'TIC:{text}'

    return None


def extract_native_id_from_row(row) -> str:
    """
    Extract a deterministic native mission key from one MAST search table row.
    """
    target_name = str(row['target_name']).strip()
    obs_collection = str(row['obs_collection']) if 'obs_collection' in row.colnames else ''
    mission_text = str(row['mission']) if 'mission' in row.colnames else ''

    if obs_collection == 'TESS' or 'TESS' in mission_text:
        tic_digits = re.sub(r'\D', '', target_name)
        if tic_digits:
            return f'TIC:{tic_digits}'

    if obs_collection == 'Kepler' or 'Kepler' in mission_text:
        kic_digits = re.sub(r'\D', '', target_name)
        if kic_digits:
            return f'KIC:{kic_digits}'

    if obs_collection == 'K2' or 'K2' in mission_text:
        epic_digits = re.sub(r'\D', '', target_name)
        if epic_digits:
            return f'EPIC:{epic_digits}'

    return f'{obs_collection or "UNKNOWN"}:{target_name}'


def native_id_to_search_target(native_id: str) -> str:
    """Convert a native cache key back into a Lightkurve search target string."""
    prefix, ident = native_id.split(':', 1)
    if prefix == 'TIC':
        return f'TIC {ident}'
    if prefix == 'KIC':
        return f'KIC {ident}'
    if prefix == 'EPIC':
        return f'EPIC {ident}'
    return ident


def _query_coord_from_inputs(target: str, search_mode: str, resolved_coords: dict | None) -> SkyCoord | None:
    if search_mode == 'resolved_coordinates' and resolved_coords:
        ra = resolved_coords.get('ra')
        dec = resolved_coords.get('dec')
        if ra is not None and dec is not None:
            try:
                return SkyCoord(f'{ra} {dec}', unit=(u.hourangle, u.deg))
            except Exception:
                try:
                    return SkyCoord(f'{ra} {dec}', unit=(u.deg, u.deg))
                except Exception:
                    pass
    if search_mode == 'coordinates_only':
        try:
            return SkyCoord(target, unit=(u.deg, u.deg))
        except Exception:
            try:
                return SkyCoord(target, unit=(u.hourangle, u.deg))
            except Exception:
                pass
    return None


def _row_distance_arcsec(row, query_coord: SkyCoord | None) -> float:
    if 'distance' in row.colnames and row['distance'] is not None:
        try:
            val = row['distance']
            if hasattr(val, 'to'):
                return float(val.to(u.arcsec).value)
            return float(val)
        except Exception:
            pass

    if query_coord is not None and 's_ra' in row.colnames and 's_dec' in row.colnames:
        try:
            row_coord = SkyCoord(ra=row['s_ra'], dec=row['s_dec'], unit=(u.deg, u.deg))
            return row_coord.separation(query_coord).arcsec
        except Exception:
            pass

    return float('inf')


def pick_closest_native_id(search_result: lk.SearchResult, query_coord: SkyCoord | None = None) -> str:
    """
    From a possibly multi-target cone search, pick the single closest native object.
    """
    table = search_result.table
    if len(table) == 0:
        raise PipeException('No data found')

    best_native_id = None
    best_distance = float('inf')

    for row in table:
        native_id = extract_native_id_from_row(row)
        distance = _row_distance_arcsec(row, query_coord)
        if distance < best_distance:
            best_distance = distance
            best_native_id = native_id

    if best_native_id is None:
        raise PipeException('Could not determine closest target from search results')

    logger.info('[SEARCH LC] Cone search narrowed to native_id=%r (closest match)', best_native_id)
    return best_native_id


def _dominant_native_id(search_result: lk.SearchResult) -> str:
    """Pick the native id that appears most often (non-cone searches with multiple targets)."""
    counts: dict[str, int] = {}
    for row in search_result.table:
        native_id = extract_native_id_from_row(row)
        counts[native_id] = counts.get(native_id, 0) + 1
    return max(counts, key=counts.get)


def fetch_comprehensive_search(native_id: str) -> lk.SearchResult:
    """
    Fetch all available light curves (all sectors, all authors) for a native mission id.
    """
    target = native_id_to_search_target(native_id)
    prefix = native_id.split(':', 1)[0]

    logger.info(
        '[SEARCH LC] Querying MAST for comprehensive metadata: native_id=%r, target=%r',
        native_id,
        target,
    )

    if prefix == 'TIC':
        result = call_with_timeout(lk.search_lightcurve, target, mission='TESS')
    elif prefix == 'KIC':
        result = call_with_timeout(lk.search_lightcurve, target, mission='Kepler')
    elif prefix == 'EPIC':
        result = call_with_timeout(lk.search_lightcurve, target, mission='K2')
    else:
        result = call_with_timeout(lk.search_lightcurve, target)

    if len(result) == 0:
        raise PipeException(f'No comprehensive light curves found for {native_id}')

    logger.info('[SEARCH LC] MAST returned %s records for %r', len(result), native_id)
    return result


def _lookup_cache_kwargs(target: str, radius: float | None, search_mode: str) -> dict:
    """Build the normalised cache key of the query-to-native-id lookup.

    The key deliberately has no ``target`` entry, so the cache layer stores it under a plain
    hash name and never applies its coordinate tolerance (which could return a neighbour).

    Args:
        target (str): Object name or coordinate string.
        radius (float | None): Cone radius in arcsec, or None.
        search_mode (str): Search mode of the query.

    Returns:
        dict: Keyword arguments for the ``tess_cache`` functions.
    """
    return dict(query=' '.join(str(target).split()).lower(), radius=radius, search_mode=search_mode)


def get_cached_native_id(target: str, radius: float | None = None, search_mode: str = 'object_name') -> str | None:
    """Return the native id remembered for this query, if any.

    Args:
        target (str): Object name or coordinate string.
        radius (float | None): Cone radius in arcsec, or None.
        search_mode (str): Search mode of the query.

    Returns:
        str | None: Native id such as ``TIC:123``, or None if the query was never resolved.
    """
    return cache.load(LOOKUP_CACHE_PREFIX, **_lookup_cache_kwargs(target, radius, search_mode))


def delete_cached_native_id(target: str, radius: float | None = None, search_mode: str = 'object_name') -> bool:
    """Forget the native id remembered for this query.

    Args:
        target (str): Object name or coordinate string.
        radius (float | None): Cone radius in arcsec, or None.
        search_mode (str): Search mode of the query.

    Returns:
        bool: True if a remembered id existed and was removed.
    """
    return cache.delete_cached(LOOKUP_CACHE_PREFIX, **_lookup_cache_kwargs(target, radius, search_mode))


def resolve_native_id(
    target: str,
    radius: float | None = None,
    search_mode: str = 'object_name',
    resolved_coords: dict | None = None,
) -> str:
    """Resolve the native mission identifier (e.g. ``TIC:123``) for a search target.

    A TIC or KIC id typed by the user is parsed directly. Otherwise the id remembered for the
    same query is used; if there is none, one lightweight MAST query is made, the closest or
    dominant object is chosen and the answer is remembered on the server.

    Args:
        target (str): Object name or coordinate string.
        radius (float | None): Cone radius in arcsec, or None for a name search.
        search_mode (str): ``'object_name'`` or a coordinate mode.
        resolved_coords (dict | None): Previously resolved coordinates of the target.

    Returns:
        str: Native id in the form ``PREFIX:number``.

    Raises:
        PipeException: If MAST returns no data for the target.
    """
    native_id = parse_native_id_from_target(target)
    if native_id is not None:
        return native_id

    native_id = get_cached_native_id(target, radius, search_mode)
    if native_id is not None:
        logger.info('[CACHE HIT] native_id=%r remembered for target=%r', native_id, target)
        return native_id

    native_id = _resolve_native_id_from_mast(target, radius, search_mode, resolved_coords)
    cache.save(native_id, LOOKUP_CACHE_PREFIX, **_lookup_cache_kwargs(target, radius, search_mode))
    return native_id


def _resolve_native_id_from_mast(
    target: str,
    radius: float | None,
    search_mode: str,
    resolved_coords: dict | None,
) -> str:
    """Query MAST once and pick the native id of the closest or dominant object.

    Args:
        target (str): Object name or coordinate string.
        radius (float | None): Cone radius in arcsec, or None for a name search.
        search_mode (str): ``'object_name'`` or a coordinate mode.
        resolved_coords (dict | None): Previously resolved coordinates of the target.

    Returns:
        str: Native id in the form ``PREFIX:number``.

    Raises:
        PipeException: If MAST returns no data for the target.
    """
    query_coord = _query_coord_from_inputs(target, search_mode, resolved_coords)
    native_id = None
    is_cone = radius is not None and radius > 0

    if native_id is None:
        logger.info(
            '[SEARCH LC] Initial MAST lookup: target=%r, radius=%r, mode=%s',
            target,
            radius,
            search_mode,
        )
        if is_cone:
            initial = call_with_timeout(lk.search_lightcurve, target, radius=radius)
        else:
            initial = call_with_timeout(lk.search_lightcurve, target)

        if len(initial) == 0:
            raise PipeException('No data found')

        if is_cone or len({extract_native_id_from_row(r) for r in initial.table}) > 1:
            native_id = pick_closest_native_id(initial, query_coord)
        else:
            native_id = _dominant_native_id(initial)
            logger.info('[SEARCH LC] Resolved native_id=%r from initial search', native_id)

    return native_id


def delete_cached_search(native_id: str) -> bool:
    """Delete the cached sector list (search metadata) of one object.

    Args:
        native_id (str): Native id in the form ``PREFIX:number``.

    Returns:
        bool: True if a cached sector list existed and was removed.
    """
    return cache.delete_cached(CACHE_PREFIX, native_id=native_id)


def search_lightcurves_cached(
    target: str,
    radius: float | None = None,
    search_mode: str = 'object_name',
    resolved_coords: dict | None = None,
) -> tuple[lk.SearchResult, str]:
    """
    Search TESS/Kepler light-curve metadata with a native-id keyed cache.

    Cone searches are filtered to the closest unique object, then a comprehensive
    sector/author query is executed once and cached under the native mission id.
    """
    native_id = resolve_native_id(target, radius, search_mode, resolved_coords)

    cached = cache.load(CACHE_PREFIX, native_id=native_id)
    if cached is not None:
        logger.info(
            '[CACHE HIT] Lightcurve search metadata found for native_id=%r (%s records)',
            native_id,
            len(cached),
        )
        return cached, native_id

    logger.info('[CACHE MISS] Lightcurve search metadata NOT cached for native_id=%r', native_id)

    comprehensive = fetch_comprehensive_search(native_id)
    cache.save(comprehensive, CACHE_PREFIX, native_id=native_id)
    logger.info(
        '[CACHE SAVE] Stored %s metadata records under native_id=%r',
        len(comprehensive),
        native_id,
    )
    logger.info(f'search_lightcurves_cached: saved {len(comprehensive)} rows for {native_id!r}')

    return comprehensive, native_id


def restore_search_result(search_store: dict) -> lk.SearchResult:
    """Rebuild a Lightkurve SearchResult from a serialized store payload."""
    if not search_store or 'search_result' not in search_store:
        raise PipeException('Search metadata is missing. Run Search first.')
    table = Table.from_pandas(pd.DataFrame.from_dict(search_store['search_result']))
    return lk.SearchResult(table)
