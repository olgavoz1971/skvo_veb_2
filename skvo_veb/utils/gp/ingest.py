"""Lightcurve upload helpers for the GP page (shared bridge ingest)."""

import io
import logging

from skvo_veb.utils.lc_bridge import (
    ColumnChoice,
    choose_columns,
    drop_rows_empty_in_choice,
    ingest_volightcurve_file,
    pack_volc_to_json,
)
from skvo_veb.utils.my_tools import PipeException

logger = logging.getLogger(__name__)


def pack_uploaded_lightcurve_with_choice(
    decoded: bytes,
    filename: str,
    *,
    photometry: str | None = None,
    time: str | None = None,
    label: str | None = None,
    error: str | None = None,
) -> tuple[str, ColumnChoice]:
    """Ingests user bytes on the chosen columns and serialises them for the session cache.

    The columns come from ``choose_columns`` (the same rule as the other pages); rows
    empty in the chosen time or photometry are dropped and counted. The returned
    string is the opaque VOLightCurve transport JSON written by the Extrema modeller
    page into ``lc_session_cache`` (namespace ``gp_for_oc``), not a CurveDash payload.

    Args:
        decoded (bytes): Raw file content after base64 decode.
        filename (str): Original filename (used for format detection).
        photometry (str, optional): Photometry column picked by the user.
        time (str, optional): Time column picked by the user.
        label (str, optional): Label column picked by the user, or ``NO_LABEL``.
        error (str, optional): Suggested error column accepted by the user.

    Returns:
        tuple: Transport JSON from ``pack_volc_to_json`` and the ``ColumnChoice``.

    Raises:
        PipeException: On a read failure, a picked column that is not a candidate,
            or no row left.
    """
    volc = ingest_volightcurve_file(io.BytesIO(decoded), filename)
    try:
        choice = choose_columns(volc, photometry=photometry, time=time, label=label, error=error)
    except ValueError as exc:
        raise PipeException(str(exc)) from exc
    drop_rows_empty_in_choice(volc, choice)
    logger.info("Packed upload %s (%s rows)", filename, len(volc.table))
    return pack_volc_to_json(volc, choice), choice


def pack_uploaded_lightcurve(decoded: bytes, filename: str) -> str:
    """Ingests user bytes on the default columns and serialises them.

    Args:
        decoded (bytes): Raw file content after base64 decode.
        filename (str): Original filename (used for format detection).

    Returns:
        str: JSON transport string from ``pack_volc_to_json``.
    """
    transport, _choice = pack_uploaded_lightcurve_with_choice(decoded, filename)
    return transport
