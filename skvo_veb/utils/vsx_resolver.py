"""Name resolution through the AAVSO VSX index, shaped like the Simbad resolver."""

from __future__ import annotations

import logging

import requests
from lc_discovery.vsx import VsxNotResolvedError, resolve_vsx

from skvo_veb.utils.my_tools import PipeException
from skvo_veb.utils.simbad_resolver import SimbadResolveResult

logger = logging.getLogger(__name__)


def resolve_vsx_name(name: str) -> SimbadResolveResult:
    """Resolves an object name through VSX.

    VSX gives the designation and the position only; it gives no list of other
    names, so ``identifiers`` is empty and no archive id can be taken from it.

    Args:
        name (str): User-supplied object name.

    Returns:
        SimbadResolveResult: VSX name as ``main_id``, ICRS position, no identifiers.

    Raises:
        PipeException: When the name is empty, unknown to VSX, VSX cannot be
            reached, or its answer cannot be read.
    """
    query = str(name or "").strip()
    if not query:
        raise PipeException("Object name is empty.")
    logger.info("VSX resolve started for %r.", query)
    try:
        star = resolve_vsx(query)
    except VsxNotResolvedError as exc:
        raise PipeException(f"Object '{query}' was not found in VSX.") from exc
    except requests.RequestException as exc:
        raise PipeException(
            f"Cannot reach VSX to resolve '{query}'. Check your network connection and try again."
        ) from exc
    except ValueError as exc:
        raise PipeException(f"VSX answer for '{query}' could not be read: {exc}") from exc
    logger.info("VSX resolved %r to %r (%.5f, %.5f).", query, star.name, star.ra_deg, star.dec_deg)
    return SimbadResolveResult(
        query_name=query,
        main_id=star.name,
        identifiers=(),
        ra_deg=star.ra_deg,
        dec_deg=star.dec_deg,
    )
