import io
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
from astropy import units as u
from astropy.table import Table

from skvo_veb.utils.lc_config import (
    DEFAULT_EPOCH_JD,
    DOMAIN_FLUX,
    DOMAIN_MAG,
    EXPORT_FORMATS,
    JD_TO_MJD,
    METADATA_KEY_FILE_COMMENTS,
    METADATA_KEY_READINESS,
    METADATA_KEY_VO_ENVELOPE,
    PHOTCAL_KEY_EFFECTIVE_WAVELENGTH,
    PHOTCAL_KEY_EFFECTIVE_WAVELENGTH_UNIT,
    PHOTCAL_KEY_FILTER_IDENTIFIER,
    PHOTCAL_KEY_FILTER_NAME,
    PHOTCAL_KEY_MAG_SYS,
    PHOTCAL_KEY_ZP_FLUX,
    PHOTCAL_KEY_ZP_FLUX_UNIT,
    PHOTCAL_KEY_ZP_MAG,
    PHOTCAL_KEY_ZP_MAG_UNIT,
    VO_ENVELOPE_KEY_LIGHTCURVE_TITLE,
    PROCESSING_NOTE_LABEL,
    VO_ENVELOPE_KEY_INFOS,
    VO_ENVELOPE_KEY_PUBLICATION_ID,
    VO_ENVELOPE_KEY_TABLE_DESCRIPTION,
    VO_ENVELOPE_KEY_TABLE_NAME,
    VO_ENVELOPE_KEY_VOTABLE_DESCRIPTION,
    is_votable_export_format,
    votable_binary_encoding,
)
from skvo_veb.utils.ephemeris_origin import ephemeris_notes, epoch_is_converted
from skvo_veb.utils.lc_readiness import readiness_report
from skvo_veb.utils.my_tools import PipeException, sanitize_filename
from volightcurve import (
    ColumnLink,
    PhotCal,
    VOLightCurve,
    assign_photometry_column_semantics,
    get_time_colnames,
    get_flux_colnames,
    get_mag_colnames,
    get_label_colnames,
    DEFAULT_LABEL_UCD,
    is_mag_column,
    suggested_error_pairs,
)
from volightcurve.column_links import AMBIGUOUS as LINK_AMBIGUOUS
from volightcurve.column_links import NONE as LINK_NONE
from volightcurve.column_links import SAME_GROUP as LINK_SAME_GROUP
from volightcurve.io import (
    assemble_volightcurve,
    read_lightcurve,
    write_lightcurve,
)
from volightcurve.io_dat import read_dat_table
from volightcurve.io_errors import LightcurveIOError
from volightcurve.io_meta import narrative_file_comments
from volightcurve.time_reference import export_absolute_jd_as_time_offset
from volightcurve.vo_unit_codec import to_display, to_internal

logger = logging.getLogger(__name__)

"""
Basic lightcurve data + metadate structure is
{
    "schema": {
        "time": "jd",
        "value": "mag", 
        "error": "mag_err"
    },
    "data": [
        [2459000.5, 15.2, 0.02, "source_1"],
        [2459001.5, 15.3, 0.05, "phase_2"]
        [2459001.5, 15.3, 0.05, "sector 12345"]
    ],
    "meta": {
        "active_domain": "mag",
        "jd0": 0.0,
        "photcal": {
            "zp_flux": 3631.0,
            "zp_flux_unit": "Jy",
            "zp_mag": 0.0,
            "mag_sys": "Vega"
        }
    }
}
"""


def read_to_volc(file_source):
    """Reads a lightcurve from a file path or an in-memory binary stream.

    Loads the given data source and returns an initialised VOLightCurve instance.

    Args:
        file_source (str or file-like object): Path to the input file or an active,
            open binary stream (e.g., io.BytesIO).

    Returns:
        VOLightCurve: The ingested and processed Virtual Observatory lightcurve instance.
    """
    try:
        # VOLightCurve internally uses Table.read, which handles file-like objects
        volc = VOLightCurve(file_source)
        return volc
    except Exception as e:
        logger.error(f"VOLightCurve read failed: {e}")
        raise


_UPLOAD_ERROR_MAX_CHARS = 400
_UPLOAD_ERROR_MAX_LINES = 6
_UPLOAD_ERROR_DUMP_TAIL = " Full details were logged on the server."


def _map_io_error(exc: BaseException) -> PipeException:
    """Maps volightcurve I/O failures to ``PipeException`` for UI surfaces.

    Args:
        exc (BaseException): Error from ``read_lightcurve`` / ``write_lightcurve``.

    Returns:
        PipeException: User-facing wrapper preserving the original message.
    """
    if isinstance(exc, PipeException):
        return exc
    return PipeException(str(exc))


def _read_dat_upload_table(file_source) -> Table:
    """Compatibility wrapper: strict ``.dat`` parse via ``volightcurve.io_dat``.

    Args:
        file_source: Path or readable binary stream.

    Returns:
        astropy.table.Table: Parsed rows with ``meta['comments']`` populated.

    Raises:
        PipeException: On encoding issues, empty files, or ragged rows.
    """
    try:
        return read_dat_table(file_source)
    except LightcurveIOError as exc:
        raise _map_io_error(exc) from exc


def _first_nonempty_line(text: str) -> str:
    """Returns the first non-empty line of ``text``, or a stripped copy.

    Args:
        text (str): Exception text.

    Returns:
        str: First non-blank line, or the stripped original text.
    """
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped
    return text.strip()


def _is_noisy_parser_dump(text: str) -> bool:
    """True when exception text looks like a parser dump, not a short reason.

    Args:
        text (str): Raw ``str(exc)``.

    Returns:
        bool: True for long, multi-line, or traceback-like messages.
    """
    if len(text) > _UPLOAD_ERROR_MAX_CHARS:
        return True
    if text.count("\n") >= _UPLOAD_ERROR_MAX_LINES:
        return True
    if "Traceback" in text:
        return True
    if text.lower().count("at line") >= 3:
        return True
    return False


def format_user_upload_error(exc: BaseException) -> str:
    """Returns a short user-facing message for failed lightcurve uploads.

    Shows the exception text. Parser dumps (Astropy/XML traces) are truncated
    to the first line; the full text remains in the server log.

    Args:
        exc (BaseException): Error raised during ingest.

    Returns:
        str: User-facing reason. ``PipeException`` text is kept unless it is a dump.
    """
    raw = str(exc).strip() or exc.__class__.__name__
    if isinstance(exc, PipeException) and not _is_noisy_parser_dump(raw):
        return raw
    if not _is_noisy_parser_dump(raw):
        return raw
    first = _first_nonempty_line(raw)
    if len(first) > _UPLOAD_ERROR_MAX_CHARS:
        first = first[:_UPLOAD_ERROR_MAX_CHARS].rstrip() + "..."
    if _UPLOAD_ERROR_DUMP_TAIL.strip() not in first:
        return first + _UPLOAD_ERROR_DUMP_TAIL
    return first


def ingest_volightcurve_file(
    file_source,
    filename: str,
    *,
    table_id: str | int | None = None,
) -> VOLightCurve:
    """Canonical user-upload ingest: always returns a ``VOLightCurve``.

    Thin wrapper around ``volightcurve.io.read_lightcurve``. Maps
    ``LightcurveIOError`` to ``PipeException`` for UI surfaces.

    Args:
        file_source (str or file-like): Path or open binary stream.
        filename (str): Original upload filename (required for format detection).
        table_id (str or int, optional): Select one embedded VOTable table.

    Returns:
        VOLightCurve: Parsed lightcurve with timescale and photometry metadata.

    Raises:
        PipeException: On unsupported format or parse failure.
    """
    try:
        volc = read_lightcurve(
            file_source,
            filename=filename,
            table_id=table_id,
        )
    except LightcurveIOError as exc:
        raise _map_io_error(exc) from exc
    except Exception as exc:
        # Preserve PipeException; wrap unexpected parser errors.
        if isinstance(exc, PipeException):
            raise
        logger.error("read_lightcurve failed for %s: %s", filename, exc)
        raise PipeException(str(exc)) from exc
    return volc


# Attributes set on an uploaded VOLightCurve by ``drop_rows_empty_in_choice``: numbers
# of rows dropped for an empty chosen time or photometry (``readiness_report`` reports
# them).
ROWS_WITHOUT_TIME_ATTR = "skvo_rows_without_time"
ROWS_WITHOUT_PHOTOMETRY_ATTR = "skvo_rows_without_photometry"
ROWS_SKIPPED_COLUMNS_ATTR = "skvo_rows_skipped_columns"  # set by drop_rows_empty_in_choice


def _empty_cells(column) -> np.ndarray | None:
    """Marks the cells of a column that are empty (masked) or not a finite number.

    Args:
        column: Table column.

    Returns:
        numpy.ndarray or None: Boolean mask, or ``None`` when the values are not numbers
            (then nothing can be said about them here).
    """
    try:
        values = np.ma.filled(np.ma.asarray(column, dtype=float), np.nan)
    except (TypeError, ValueError):
        return None
    return np.ma.getmaskarray(column) | ~np.isfinite(values)


def ingest_lightcurve_file(file_source, filename: str):
    """Ingests an uploaded lightcurve file into a ``CurveDash`` instance.

    Always goes through ``ingest_volightcurve_file`` then ``volc_to_curvedash``.
    PhotCal on the ``CurveDash`` is whatever the ``VOLightCurve`` already holds
    after promotion (VOTable photcal GROUP, or ``# MAG0=`` / ``# FILTER=`` on
    ``.dat``). File extension is not used as a photcal gate.

    Rows are ordered by absolute Julian Date in ``volc_to_curvedash`` (Skvo
    boundary; ``volightcurve`` itself does not reorder).

    ``.dat`` files use strict row validation in ``volightcurve.io_dat`` (fixed
    column count per row; no padding). Failures raise ``PipeException`` with
    line numbers.

    Args:
        file_source (str or file-like): Path or open binary stream.
        filename (str): Original upload filename used for format detection.

    Returns:
        CurveDash: Parsed application lightcurve state.
    """
    lcd, _choice = ingest_lightcurve_with_choice(file_source, filename)
    return lcd


def ingest_lightcurve_with_choice(
    file_source,
    filename: str,
    *,
    photometry: str | None = None,
    time: str | None = None,
    label: str | None = None,
    error: str | None = None,
):
    """Ingests an uploaded lightcurve on the chosen columns (``choose_columns``).

    Rows without a value in the chosen time or photometry column are dropped and
    counted (``drop_rows_empty_in_choice``); the readiness report carries the counts.

    Args:
        file_source (str or file-like): Path or open binary stream.
        filename (str): Original upload filename used for format detection.
        photometry (str, optional): Photometry column picked by the user.
        time (str, optional): Time column picked by the user.
        label (str, optional): Label column picked by the user, or ``NO_LABEL``.
        error (str, optional): Suggested error column accepted by the user.

    Returns:
        tuple: ``(CurveDash, ColumnChoice)``.

    Raises:
        PipeException: On a read failure, a picked column that is not a candidate,
            or no row left.
    """
    volc = ingest_volightcurve_file(file_source, filename)
    try:
        choice = choose_columns(volc, photometry=photometry, time=time, label=label, error=error)
    except ValueError as exc:
        raise PipeException(str(exc)) from exc
    drop_rows_empty_in_choice(volc, choice)
    lcd = volc_to_curvedash(volc, filename, choice=choice)
    return lcd, choice


# Short notes for the user: the sense only; the Columns section shows the details.
ERRORS_GUESSED = "Errors guessed from the column names"
TIME_GUESSED = "Time column guessed"


def column_choice_message(choice: "ColumnChoice") -> str | None:
    """Says, in a few words, what the file leaves open about the columns: the error and the time.

    Args:
        choice (ColumnChoice): Result of ``choose_columns``.

    Returns:
        str or None: ``ERRORS_GUESSED`` when the error column is only suggested,
            ``TIME_GUESSED`` when the time column is the first of several; ``None`` when
            the file settles both or the user picked them. The Columns section shows which.
    """
    parts = []
    if choice.error_suggested:
        parts.append(ERRORS_GUESSED)
    if choice.time_reason == TIME_FIRST_OF_SEVERAL:
        parts.append(TIME_GUESSED)
    return " ".join(f"{part}." for part in parts) or None


# We need this to tame our float types zoo
class LCEncoder(json.JSONEncoder):
    """Custom JSON encoder handling NumPy primitives, arrays, and Astropy objects.

    Extends json.JSONEncoder to map types like float32, int64, and numpy.ndarray to standard,
    serialisable Python primitives, preventing float precision loss and serialisation errors.
    """

    def default(self, obj):
        if isinstance(obj, (np.floating, np.float32, np.float64)):
            return float(obj)
        if isinstance(obj, (np.integer, np.int32, np.int64)):
            return int(obj)
        if isinstance(obj, np.ndarray):
            return obj.tolist()
        # Fallback to the standard encoder
        return super().default(obj)


def pack_volc_to_json(lc: VOLightCurve, choice: "ColumnChoice | None" = None):
    """Packs a VOLightCurve instance into a compact, standardized JSON schema for Web/JS transport.

    Extracts core time, photometry, error, and flag series alongside associated ZeroPoint
    photometric calibrations and timescale offsets, converting them to native serialisable types.
    The columns come from ``choose_columns``; the ``flag`` series is the chosen label
    column (the GP page draws it as per-row labels).

    Args:
        lc (VOLightCurve): The input lightcurve container.
        choice (ColumnChoice, optional): Columns to pack; ``None`` takes the defaults
            of ``choose_columns``.

    Returns:
        str: A JSON-encoded string describing the schema, metadata, and observations.

    Raises:
        ValueError: If no time or photometry column is found.
    """
    if choice is None:
        choice = choose_columns(lc)
    time_col = choice.time
    primary_col = choice.photometry
    error_col = choice.error
    flag_col = choice.label

    # Photometry calibration extraction (full photcal GROUP)
    photcal_meta = _extract_photcal_meta(lc, primary_col)
    active_domain = "mag" if is_mag_column(lc.table, primary_col) else "flux"
    phot_unit = to_internal(lc.table[primary_col].unit)

    # Data Extraction
    # .value is used to strip Astropy units before JSON serialization
    # Fail fast on relative times without an origin; absolute times need no offset.
    _absolute_jd_from_time_column(lc, time_col)
    t = lc[time_col].value
    v = lc[primary_col].value

    # Use .tolist() or raw arrays to handle potential None/nulls safely
    e = lc[error_col].value if error_col else [None] * len(v)

    # Labels can be mixed types; .value (if it's a Quantity) or raw column
    f_data = lc.table[flag_col] if flag_col else [None] * len(v)
    f = f_data.value if hasattr(f_data, 'value') else f_data

    # Final Construction
    table_meta = lc.table.meta or {}
    meta_block = {
        "active_domain": active_domain,
        "jd0": 0.0 if lc.timesys.jd0 is None else lc.timesys.jd0,
        "photcal": photcal_meta,
        METADATA_KEY_READINESS: readiness_report(lc, primary_col),
    }
    if active_domain == "flux":
        meta_block["flux_unit"] = phot_unit
    else:
        meta_block["mag_unit"] = phot_unit or "mag"
    timesys = lc.timesys
    if timesys is not None:
        if timesys.timescale:
            meta_block["timescale"] = str(timesys.timescale).upper()
        if timesys.refposition:
            meta_block["refposition"] = str(timesys.refposition).upper()
    if table_meta.get("period") is not None:
        meta_block["period"] = float(table_meta["period"])
    if table_meta.get("epoch") is not None:
        try:
            meta_block["epoch"] = float(lc.get_epoch_jd())
        except (ValueError, TypeError) as exc:
            logger.warning("Could not normalise epoch for transport JSON: %s", exc)

    meta_block[METADATA_KEY_VO_ENVELOPE] = _extract_vo_envelope_meta(
        lc,
        filename=str(
            table_meta.get("name")
            or table_meta.get("ID")
            or table_meta.get("lightcurve_title")
            or "lightcurve"
        ),
    )
    narrative = narrative_file_comments(
        table_meta.get("comments"),
        colnames=list(lc.table.colnames),
    )
    if narrative:
        meta_block[METADATA_KEY_FILE_COMMENTS] = narrative

    struct = {
        "schema": {
            "time": time_col,
            "value": primary_col,
            "error": error_col,  # None if missing
            "flag": flag_col,  # None if missing
        },
        "data": [list(row) for row in zip(t, v, e, f)],
        "meta": meta_block,
    }

    return json.dumps(struct, cls=LCEncoder)


def _transport_flag_column_to_labels(flag_values) -> np.ndarray:
    """Maps transport flag cells to string labels for ``CurveDash`` export.

    Args:
        flag_values: Column from transport ``data`` (index 3).

    Returns:
        numpy.ndarray: Object-dtype label array aligned with photometry rows.
    """
    labels = []
    for raw in flag_values:
        if raw is None:
            labels.append("")
        else:
            labels.append(str(raw))
    return np.asarray(labels, dtype=object)


def curvedash_from_transport_json(
    json_str: str,
    *,
    source_name: str | None = None,
):
    """Builds a ``CurveDash`` from GP/Dash transport JSON for bridge export.

    Args:
        json_str (str): Serialised packet from ``pack_volc_to_json`` (possibly
            updated by GP detrend or other prep steps).
        source_name (str, optional): Original upload filename for metadata title.

    Returns:
        CurveDash: Instance ready for ``export_curvedash``.

    Raises:
        PipeException: When the payload is empty or structurally invalid.
    """
    from skvo_veb.utils.curve_dash import CurveDash

    if not json_str or not str(json_str).strip():
        raise PipeException("No light curve data to export.")

    try:
        packet = json.loads(json_str)
    except json.JSONDecodeError as exc:
        raise PipeException(f"Light curve transport JSON is invalid: {exc}") from exc

    data = packet.get("data")
    if not data:
        raise PipeException("Light curve transport contains no observations.")

    meta = packet.get("meta") or {}
    schema = packet.get("schema") or {}
    arr = np.array(data, dtype=object)
    if arr.ndim != 2 or arr.shape[1] < 2:
        raise PipeException("Light curve transport rows are malformed.")

    t_raw = arr[:, 0].astype(float)
    v_raw = arr[:, 1].astype(float)
    jd0 = float(_jd0_from_packet_meta(meta) or 0.0)
    jd = t_raw + jd0

    has_err = schema.get("error") is not None
    if has_err and arr.shape[1] > 2:
        err_list = []
        for cell in arr[:, 2]:
            if cell is None:
                err_list.append(np.nan)
                continue
            try:
                val = float(cell)
            except (TypeError, ValueError):
                err_list.append(np.nan)
                continue
            err_list.append(val if np.isfinite(val) else np.nan)
        err = np.asarray(err_list, dtype=float)
    else:
        err = np.full_like(v_raw, np.nan, dtype=float)

    if arr.shape[1] > 3 and schema.get("flag") is not None:
        label = _transport_flag_column_to_labels(arr[:, 3])
    else:
        label = np.full(len(v_raw), "", dtype=object)

    active_domain = meta.get("active_domain") or DOMAIN_MAG
    photcal = meta.get("photcal") or {}
    timescale = str(meta["timescale"]).lower() if meta.get("timescale") else None

    if source_name:
        stem = Path(source_name).stem
        display_name = stem
    else:
        display_name = meta.get("name") or "gp_lightcurve"
        stem = str(display_name)

    common_kwargs = dict(
        name=stem,
        title=stem,
        jd=jd,
        label=label,
        time_unit="d",
        timescale=timescale,
        photcal=photcal,
        period=meta.get("period"),
        epoch=meta.get("epoch"),
        period_unit="d",
        active_domain=active_domain,
    )

    if active_domain == DOMAIN_MAG:
        lcd = CurveDash(
            **common_kwargs,
            mag=v_raw,
            mag_err=err,
            mag_unit=str(meta.get("mag_unit") or "mag"),
        )
    else:
        flux_unit = to_internal(
            meta.get("flux_unit") or photcal.get(PHOTCAL_KEY_ZP_FLUX_UNIT)
        )
        lcd = CurveDash(
            **common_kwargs,
            flux=v_raw,
            flux_err=err,
            flux_unit=flux_unit,
        )

    envelope = meta.get(METADATA_KEY_VO_ENVELOPE)
    if envelope:
        lcd.metadata[METADATA_KEY_VO_ENVELOPE] = envelope
    file_comments = meta.get(METADATA_KEY_FILE_COMMENTS)
    if file_comments:
        lcd.metadata[METADATA_KEY_FILE_COMMENTS] = list(file_comments)

    return lcd


def photometry_yaxis_title(view_mode: str, meta: dict) -> str:
    """Builds a photometry y-axis title with units (``flux,Jy`` / ``magnitude,mag``).

    Args:
        view_mode (str): ``mag`` or ``flux`` for the plotted domain.
        meta (dict): Transport packet ``meta`` (may include ``flux_unit``,
            ``mag_unit``, and ``photcal``).

    Returns:
        str: Axis title such as ``flux,Jy`` or ``magnitude,mag``; plain
        ``flux`` when the column has no unit.
    """
    if view_mode == DOMAIN_MAG:
        unit = str(meta.get("mag_unit") or "mag").strip() or "mag"
        return f"magnitude,{unit}"

    flux_unit = to_internal(meta.get("flux_unit"))
    if flux_unit is None:
        return "flux"
    return f"flux,{to_display(flux_unit)}"


def unpack_json_for_plotly(json_str: str, view_mode='mag'):
    """Lean NumPy decoder that unpacks a transport JSON package and prepares arrays for Plotly rendering.

    Optimized for high-speed operation inside Dash callbacks, decoding and cleansing 
    data streams (e.g. handling NaNs in TESS datasets) without the overhead of Pandas.

    Args:
        json_str (str): The serialised JSON transport string.
        view_mode (str, optional): The target visual domain ('mag' or 'flux'). Defaults to 'mag'.

    Returns:
        dict: A dictionary containing NumPy arrays or Series for rendering:
            - 'x': Cleverly cleansed, absolute Julian Dates.
            - 'y': Calibrated photometry values.
            - 'err': Cleansed uncertainties (or None).
            - 'flag': Custom metadata flags or group sectors.
            - 'x_label': X-axis plotting label.
            - 'y_label': Y-axis plotting label.
            - 'is_mag': Flag denoting if Y-data is currently represented in magnitude space.
    """
    packet = json.loads(json_str)
    meta = packet['meta']
    photcal = meta['photcal']

    # Convert list of lists to a 2D NumPy array
    # Array indices: 0=time, 1=value, 2=error, 3=flag
    data = np.array(packet['data'], dtype=object)

    # Raw extraction
    t_raw = data[:, 0].astype(float)
    v_raw = data[:, 1].astype(float)

    # Cleansing (particularly important for TESS lightcurves)
    valid_mask = ~np.isnan(t_raw) & ~np.isnan(v_raw)
    t = t_raw[valid_mask]
    v = v_raw[valid_mask]

    # Handle the 'None' in errors safely
    e_raw = data[valid_mask, 2] # Apply mask to row indexing
    has_err = packet['schema']['error'] is not None
    e = e_raw.astype(float) if has_err else None

    # e_raw = data[:, 2]
    # has_err = packet['schema']['error'] is not None
    # e = e_raw.astype(float) if has_err else None

    f = data[valid_mask, 3]     # Apply mask, keep flags as objects/strings
    # f = data[:, 3]

    # apply JD0 (packed from VOLightCurve.timesys.jd0)
    jd0 = _jd0_from_packet_meta(meta)
    if jd0:
        t += jd0

    # Domain Logic
    current_domain = meta['active_domain']
    y_data = v
    e_data = e

    if view_mode != current_domain:
        pc = photcal_from_metadata(photcal)
        flux_unit = pc.zp_flux.unit

        if view_mode == DOMAIN_FLUX and current_domain == DOMAIN_MAG:
            mag_q = v * u.mag
            flux_q = pc.mag_to_flux(mag_q)
            y_data = np.asarray(flux_q.value, dtype=float)
            if has_err:
                err_q = e * u.mag
                e_data = np.asarray(
                    pc.mag_err_to_flux_err(mag_q, err_q).value, dtype=float
                )

        elif view_mode == DOMAIN_MAG and current_domain == DOMAIN_FLUX:
            mask = v > 0
            y_data = np.full_like(v, np.nan)
            flux_q = v[mask] * flux_unit
            y_data[mask] = np.asarray(pc.flux_to_mag(flux_q).value, dtype=float)

            if has_err:
                e_data = np.full_like(e, np.nan)
                err_q = e[mask] * flux_unit
                e_data[mask] = np.asarray(
                    pc.flux_err_to_mag_err(flux_q, err_q).value, dtype=float
                )

    return {
        'x': t,
        'y': y_data,
        'err': e_data,
        'flag': f,
        'x_label': "Julian Date (JD)",
        'y_label': photometry_yaxis_title(view_mode, meta),
        'is_mag': (view_mode == 'mag'),
        'timescale': meta.get('timescale'),
        'refposition': meta.get('refposition'),
    }


def get_flux_fragment(json_str: str, jd_min: float, jd_max: float) -> pd.DataFrame:
    """Extracts a JD-sliced fragment of the lightcurve in the physical FLUX domain.

    Useful for supplying raw flux data directly to mathematical modules (such as Gaussian Processes).

    Args:
        json_str (str): The serialised JSON transport string.
        jd_min (float): The minimum absolute Julian Date bound.
        jd_max (float): The maximum absolute Julian Date bound.

    Returns:
        pandas.DataFrame: A DataFrame containing 'jd', 'flux', and 'flux_err' columns.
    """
    # We force view_mode='flux' so the bridge handles the math
    lc = unpack_json_for_plotly(json_str, view_mode='flux')

    # Build the DataFrame
    df = pd.DataFrame({
        'jd': lc['x'],
        'flux': lc['y'],
        'flux_err': lc['err'] if lc['err'] is not None else np.nan
    })

    # Slice by JD
    mask = (df['jd'] >= jd_min) & (df['jd'] <= jd_max)
    frag = df[mask].copy()

    # Drop any row where flux is NaN (FOR TESS!)
    frag = frag.dropna(subset=['jd', 'flux'])

    return frag


def get_jd_limits(json_str):
    """Extracts the absolute minimum and maximum Julian Date bounds from the lightcurve transport.

    Args:
        json_str (str): The serialised JSON transport string.

    Returns:
        tuple of float: (min_jd, max_jd) defining the full observation window.
    """
    packet = json.loads(json_str)
    # Our 'data' array always has JD at index 0
    times = [row[0] for row in packet['data']]
    jd0 = packet['meta'].get('jd0', 0)
    return min(times) + jd0, max(times) + jd0


def get_intervals_from_phase(json_str, phi_min: float, phi_max: float, period: float, epoch=None, observation_jd_bounds=None):
    """Converts selected phase boundaries into concrete absolute JD intervals.

    Identifies which cycles fall within the dataset's time window, maps phase coordinates back
    to absolute dates, and clips them to the bounds of the actual observations.

    Args:
        json_str (str): The serialised JSON transport string.
        phi_min (float): Minimum phase selection bound (may be below 0 on the extended prep axis).
        phi_max (float): Maximum phase selection bound (may exceed 1 on the extended prep axis).
        period (float): Fold period of the star in days.
        epoch (float, optional): Reference zero-phase epoch Julian Date.
            Defaults to the start of the dataset.
        observation_jd_bounds (tuple, optional): ``(jd_min, jd_max)`` to restrict cycle
            clipping (prep working range). When omitted, uses the full light curve span.

    Returns:
        list of list: A list of absolute time segments [[start_jd, end_jd], ...]
            clipped to the observation window.
    """
    jd_start, jd_end = get_jd_limits(json_str)
    if observation_jd_bounds is not None:
        w0, w1 = sorted((float(observation_jd_bounds[0]), float(observation_jd_bounds[1])))
        jd_start = max(jd_start, w0)
        jd_end = min(jd_end, w1)
        if jd_end <= jd_start:
            return []
    t0 = epoch if epoch is not None else jd_start

    # Cycle detection
    e_start = np.floor((jd_start - t0) / period)
    e_end = np.ceil((jd_end - t0) / period)

    intervals = []
    for e in np.arange(e_start, e_end + 1):
        t_start = t0 + period * (e + phi_min)
        t_end = t0 + period * (e + phi_max)

        # Clip to observation window
        actual_start = max(t_start, jd_start)
        actual_end = min(t_end, jd_end)

        if actual_end > actual_start:
            intervals.append([round(actual_start, 6), round(actual_end, 6)])

    return intervals


def phase_vrect_bounds_for_jd_interval(
    jd_min: float,
    jd_max: float,
    epoch_jd: float,
    period: float,
) -> list[tuple[float, float]]:
    """Maps a stored absolute-JD interval to phase-axis vrect bounds for display only.

    Does not modify the interval. Uses the same folding convention as the GP prep plot:
    ``phase = ((JD - epoch) / period) % 1``.

    Args:
        jd_min (float): Interval start in absolute Julian Date.
        jd_max (float): Interval end in absolute Julian Date.
        epoch_jd (float): Folding epoch (absolute JD).
        period (float): Fold period in days.

    Returns:
        list[tuple[float, float]]: One or two ``(x0, x1)`` pairs on ``[0, 1]`` (wrap splits).
    """
    if period <= 0 or not np.isfinite(period):
        return []
    start = float(min(jd_min, jd_max))
    end = float(max(jd_min, jd_max))
    if end <= start:
        return []

    phi0 = ((start - epoch_jd) / period) % 1.0
    phi1 = ((end - epoch_jd) / period) % 1.0

    if (end - start) >= period:
        return [(0.0, 1.0)]
    if phi0 <= phi1:
        return [(phi0, phi1)]
    return [(phi0, 1.0), (0.0, phi1)]


def pretty_print_lc_json(json_str: str, max_rows: int = 5):
    """Parses a lightcurve JSON transport package and prints a clean, human-readable summary.

    Useful for terminal-based validation and debugging, displaying active domains, calibrations,
    schemas, and a head/tail slice of observations.

    Args:
        json_str (str): The serialised JSON transport string.
        max_rows (int, optional): The number of rows from the head and tail to display.
            Defaults to 5.
    """
    try:
        packet = json.loads(json_str)
    except json.JSONDecodeError:
        logger.error("Error: Input is not a valid JSON string.")
        return

    schema = packet.get("schema", {})
    meta = packet.get("meta", {})
    photcal = meta.get("photcal", {})
    data = packet.get("data", [])

    lines = [
        "=" * 80,
        f"{'VOLightCurve JSON Transport Package':^80}",
        "=" * 80,
        f"PRIMARY DOMAIN: {meta.get('active_domain', 'Unknown').upper()}",
        f"JD0 (Offset):   {meta.get('jd0', 'N/A')}",
        f"CALIBRATION:    Sys: {photcal.get('mag_sys', 'N/A')}",
        f"                ZP Mag:  {photcal.get('zp_mag')} {photcal.get('zp_mag_unit')}",
        f"                ZP Flux: {photcal.get('zp_flux')} "
        f"{to_display(to_internal(photcal.get('zp_flux_unit')))}",
        "-" * 80,
        "SCHEMA / COLUMN MAPPING:",
    ]
    for key, colname in schema.items():
        label = colname if colname else "[Not Provided]"
        lines.append(f"  {key:10} -> {label}")
    lines.append("-" * 80)

    total_rows = len(data)
    lines.append(f"DATA ({total_rows} rows):")

    h_time = schema.get('time') or "Time"
    h_val = schema.get('value') or "Value"
    h_err = schema.get('error') or "Error"
    h_flag = schema.get('flag') or "Flag"

    headers = [h_time, h_val, h_err, h_flag]
    lines.append(f"  {' | '.join([f'{h:^18}' for h in headers])}")
    lines.append(f"  {'-' * 78}")

    def format_row(row):
        parts = []
        for item in row:
            if item is None:
                parts.append(f"{'-':^18}")
            elif isinstance(item, float):
                # 6 decimal places is plenty for a quick look
                parts.append(f"{item:^18.6f}")
            else:
                parts.append(f"{str(item):^18}")
        return " | ".join(parts)

    if total_rows > (max_rows * 2):
        for row in data[:max_rows]:
            lines.append(f"  {format_row(row)}")

        divider = [". . ."] * 4
        lines.append(f"  {' | '.join([f'{d:^18}' for d in divider])}")

        for row in data[-max_rows:]:
            lines.append(f"  {format_row(row)}")
    else:
        for row in data:
            lines.append(f"  {format_row(row)}")

    lines.append("=" * 80)
    for line in lines:
        logger.info(line)


def _parse_list_meta(value):
    """Normalises a VOTable PARAM value into a list of strings.

    Args:
        value: Scalar, comma-separated string, or list from table metadata.

    Returns:
        list of str or None: Parsed list values.
    """
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value]
    if isinstance(value, str):
        parts = [v.strip() for v in value.split(',') if v.strip()]
        return parts or None
    return [str(value)]


def build_curvedash_title(lcd) -> str:
    """Builds a human-readable plot title from CurveDash metadata.

    Mirrors the title format produced by ``tess_lc_builder`` for archive downloads.

    Args:
        lcd (CurveDash): Application lightcurve with populated metadata.

    Returns:
        str: Title string for Plotly figures and export metadata.
    """
    from skvo_veb.utils.curve_dash import CurveDash

    if not isinstance(lcd, CurveDash):
        return 'Uploaded lightcurve'

    meta = lcd.metadata or {}
    stored = meta.get('title') or lcd.title
    if stored:
        return stored

    lookup = meta.get('lookup_name') or ''
    name = meta.get('name') or ''
    parts = []
    if lookup:
        parts.append(str(lookup))
    if name and str(name) != str(lookup):
        parts.append(str(name))

    sectors = _parse_list_meta(meta.get('sectors'))
    if sectors:
        parts.append(f"sector: {','.join(sectors)}")

    authors = _parse_list_meta(meta.get('authors'))
    if authors:
        parts.append(f"author: {','.join(authors)}")

    flux_origins = _parse_list_meta(meta.get('flux_origins'))
    if flux_origins:
        parts.append(f"methods: {','.join(flux_origins)}")

    if parts:
        return ' '.join(parts)
    return name or lookup or 'Uploaded lightcurve'


def photcal_from_metadata(photcal: dict | None) -> PhotCal:
    """Builds a ``PhotCal`` from CurveDash ``metadata['photcal']``.

    Required keys: ``PHOTCAL_KEY_ZP_FLUX`` and ``PHOTCAL_KEY_ZP_MAG``.
    ``PHOTCAL_KEY_ZP_FLUX_UNIT`` is optional; when absent or empty the zero-point
    flux is dimensionless. Other magnitude-system and unit keys pass through when
    present.

    Args:
        photcal (dict): Serialised photcal GROUP from CurveDash metadata.

    Returns:
        PhotCal: Calibration for mag/flux conversion.

    Raises:
        ValueError: If required zero-point fields are missing.
    """
    if not photcal:
        raise ValueError("photcal metadata is required for domain conversion.")

    zp_flux = photcal.get(PHOTCAL_KEY_ZP_FLUX)
    zp_mag = photcal.get(PHOTCAL_KEY_ZP_MAG)
    zp_flux_unit = photcal.get(PHOTCAL_KEY_ZP_FLUX_UNIT)
    if zp_flux is None or zp_mag is None:
        raise ValueError(
            "Incomplete photcal metadata for conversion: "
            "require zp_flux and zp_mag."
        )

    kwargs = {
        "zp_flux": float(zp_flux),
        "zp_mag": float(zp_mag),
        "zp_flux_unit": to_internal(zp_flux_unit),
    }
    zp_mag_unit = photcal.get(PHOTCAL_KEY_ZP_MAG_UNIT)
    if zp_mag_unit:
        kwargs["zp_mag_unit"] = zp_mag_unit
    mag_sys = photcal.get(PHOTCAL_KEY_MAG_SYS)
    if mag_sys:
        kwargs["mag_sys"] = mag_sys
    return PhotCal(**kwargs)


def _jd0_from_packet_meta(meta: dict) -> float:
    """Returns JD0 from a JSON transport packet ``meta`` block.

    The value is written by ``pack_volc_to_json`` from ``VOLightCurve.timesys.jd0``.

    Args:
        meta (dict): Transport ``meta`` block.

    Returns:
        float: Julian Date origin offset (``0.0`` is valid when explicitly stored).

    Raises:
        ValueError: If ``jd0`` is absent from ``meta``.
    """
    if "jd0" not in meta:
        raise ValueError(
            "Transport meta missing 'jd0' (expected from VOLightCurve.timesys.jd0)."
        )
    return float(meta["jd0"])


def parse_unit_text(unit_str):
    """Parses a stored unit label without inventing a unit.

    1. Absent or dimensionless (``to_internal`` gives ``None``): returns ``None``.
    2. Astropy generic syntax: every label this application stores parses here
       (``count/s``, ``electron s-1``, ``electron / s``, ``d``, ``Jy``, ``mag``).
    3. Only for quoted VOUnit text (``'electron'.s**-1``), which the generic syntax
       cannot read: VOUnit syntax. Not for other text: Astropy 6.1.7 would invent
       units for garbage such as ``foo/s`` in VOUnit syntax; 8.0.3 rejects them.
       An unquoted ``electron`` never reaches VOUnit here, so the quoted
       ``'electron'`` of Gaia DR4 files stays parsable in this process
       (volightcurve docs/known_issues.md, issue 5).

    Args:
        unit_str: Unit label (string, Astropy unit or ``None``).

    Returns:
        astropy.units.UnitBase or None: The unit, ``None`` when absent or dimensionless.

    Raises:
        ValueError: When the label is not a unit in either syntax.
    """
    internal = to_internal(unit_str)
    if internal is None:
        return None
    try:
        return u.Unit(internal)
    except (ValueError, TypeError):
        pass
    if "'" in internal:
        try:
            return u.Unit(internal, format="vounit")
        except (ValueError, TypeError) as exc:
            raise ValueError(f"unit {internal!r} cannot be parsed: {exc}") from exc
    raise ValueError(f"unit {internal!r} cannot be parsed")


def _export_column_unit(unit_str):
    """Returns the unit of an exported photometry column; never drops the label.

    A label that ``parse_unit_text`` cannot read is written as given (Astropy
    ``UnrecognizedUnit``, which volightcurve writes verbatim) with a warning. A
    conversion that needs the unit reports it then.

    Args:
        unit_str: Stored unit label (not ``None``).

    Returns:
        astropy.units.UnitBase: Parsed unit, or the label as an unrecognised unit.
    """
    try:
        unit = parse_unit_text(unit_str)
    except ValueError as exc:
        logger.warning("Photometric unit written as given, it cannot be parsed: %s", exc)
        return u.Unit(str(unit_str).strip(), parse_strict="silent")
    return unit if unit is not None else u.dimensionless_unscaled


def _unit_to_storage_string(unit) -> str | None:
    """Serialises an Astropy unit for CurveDash metadata storage.

    Dimensionless / empty / Astropy ``---`` map to ``None`` (internal unitless).
    VOUnit cannot represent every Astropy unit (for example TESS ``electron``);
    non-standard units fall back to Astropy's canonical string form.

    Args:
        unit: Physical unit to serialise (Astropy unit, string, or ``None``).

    Returns:
        str or None: Unit label for application metadata, or ``None`` when unitless.
    """
    internal = to_internal(unit)
    if internal is None:
        return None
    try:
        return u.Unit(internal).to_string("vounit")
    except (ValueError, u.UnitsError, u.UnitTypeError):
        return internal


def _serialise_photcal_group(photdm, table_meta: dict | None = None) -> dict:
    """Serialises an IVOA photcal GROUP into CurveDash ``metadata['photcal']``.

    Reads filter and zero-point fields from ``PhotDM`` / table metadata only;
    no bridge-level calibration defaults are invented.

    Args:
        photdm: ``PhotDM`` chosen by ``_stored_calibration``, or None.
        table_meta (dict, optional): Table-level metadata (e.g. ECSV ``filter`` param).

    Returns:
        dict: JSON-serialisable photcal GROUP metadata.
    """
    meta: dict = {}
    table_meta = table_meta or {}

    phot_filter = photdm.filter if photdm else None
    if phot_filter and phot_filter.filter_id:
        meta[PHOTCAL_KEY_FILTER_IDENTIFIER] = phot_filter.filter_id
    if phot_filter and phot_filter.spectral_location is not None:
        try:
            wl_m = phot_filter.spectral_location.to(u.m)
            meta[PHOTCAL_KEY_EFFECTIVE_WAVELENGTH] = float(wl_m.value)
            meta[PHOTCAL_KEY_EFFECTIVE_WAVELENGTH_UNIT] = "m"
        except (u.UnitsError, u.UnitTypeError, TypeError, ValueError) as exc:
            logger.warning("Could not serialise effective wavelength: %s", exc)

    filter_name = table_meta.get("filter") or table_meta.get("filter_name")
    if not filter_name and phot_filter and phot_filter.name:
        filter_name = phot_filter.name  # photDM:PhotometryFilter.name of the group
    if not filter_name and phot_filter and phot_filter.filter_id:
        filter_name = phot_filter.filter_id
    if filter_name:
        meta[PHOTCAL_KEY_FILTER_NAME] = str(filter_name)

    photcal = photdm.photcal if photdm else None
    if photcal is not None:
        if photcal.zp_flux is not None:
            meta[PHOTCAL_KEY_ZP_FLUX] = float(photcal.zp_flux.value)
            # Truly invalid unit strings stay as text for Ticket 7 reconcile.
            # Astropy empty / ``---`` already normalised to ``None`` in PhotCal.
            if getattr(photcal, "_zp_flux_unit_unparsed", False):
                meta[PHOTCAL_KEY_ZP_FLUX_UNIT] = photcal._zp_flux_unit_text
            else:
                meta[PHOTCAL_KEY_ZP_FLUX_UNIT] = _unit_to_storage_string(
                    photcal.zp_flux.unit
                )
        if photcal.zp_mag is not None:
            meta[PHOTCAL_KEY_ZP_MAG] = float(photcal.zp_mag.value)
            if getattr(photcal, "_zp_mag_unit_unparsed", False):
                meta[PHOTCAL_KEY_ZP_MAG_UNIT] = photcal._zp_mag_unit_text
            else:
                meta[PHOTCAL_KEY_ZP_MAG_UNIT] = (
                    _unit_to_storage_string(photcal.zp_mag.unit)
                    if photcal.zp_mag.unit
                    else "mag"
                )
        if photcal.mag_sys:
            meta[PHOTCAL_KEY_MAG_SYS] = photcal.mag_sys

    return meta


CALIBRATION_HOW = {"main": "marked main", "first": "first in the file", "only": ""}


def _calibration_label(item: dict) -> str:
    """A calibration as the page names it: its type, and its identifier or GROUP ID."""
    name = item.get("identifier") or item.get("group_id")
    kind = item.get("zero_point_type") or "calibration"
    return f"{kind} ({name})" if name else kind


def _calibration_choice(volc: VOLightCurve, column: str) -> dict | None:
    """Chooses one calibration of a column; the page says which (``calibration_message``).

    The one marked main (``meta.main``, volightcurve conventions 5.18, our experiment),
    whatever its type; without a mark, the first in the file. Several marked main: none.
    The user chooses another by moving the mark in the file.

    Args:
        volc (VOLightCurve): Parsed lightcurve container.
        column (str): Photometry column.

    Returns:
        dict or None: ``chosen`` (a ``calibrations_of`` record, or None), ``how``
            (``only``, ``main``, ``first`` or ``several_main``) and ``others`` (the
            other records); None when the column has no calibration.
    """
    records = volc.calibrations_of(column)
    if not records:
        return None
    mains = [record for record in records if record["main"]]
    if len(records) == 1:
        chosen, how = records[0], "only"
    elif len(mains) > 1:
        chosen, how = None, "several_main"
    elif mains:
        chosen, how = mains[0], "main"
    else:
        chosen, how = records[0], "first"
    return {"chosen": chosen, "how": how, "others": [r for r in records if r is not chosen]}


def _summary(record: dict) -> dict:
    """The JSON-safe part of a ``calibrations_of`` record."""
    return {key: record[key] for key in ("zero_point_type", "identifier", "group_id", "description")}


def _stored_calibration(volc: VOLightCurve, column: str):
    """The one calibration of a column that CurveDash stores, and those it does not.

    ``CurveDash`` keeps one Pogson calibration per curve (its photcal record has no
    zero-point type). The calibration chosen by ``_calibration_choice`` is stored when
    it is ``Pogson`` or a filter without zero points; another type (``LinearFlux``,
    ``Asinh``) is not stored, and the column is not converted: the page says so.

    Args:
        volc (VOLightCurve): Parsed lightcurve container.
        column (str): Photometry column.

    Returns:
        tuple: ``(photdm or None, not_used)``; ``not_used`` is a list of dicts with
            ``zero_point_type``, ``identifier``, ``group_id`` and ``description``, one per
            calibration that is not stored.
    """
    choice = _calibration_choice(volc, column)
    if choice is None:
        return None, []
    chosen = choice["chosen"]
    usable = chosen is not None and (
        chosen["photdm"].photcal is None or chosen["zero_point_type"] == "Pogson"
    )
    used = chosen["photdm"] if usable else None
    records = volc.calibrations_of(column)
    not_used = [_summary(record) for record in records if record["photdm"] is not used]
    return used, not_used


def _filter_names(volc: VOLightCurve, column: str) -> str:
    """The filter names of all calibrations of a column, once each, for labels."""
    names: list[str] = []
    for photdm in volc.calibrations.get(column) or []:
        if photdm.filter_name and photdm.filter_name not in names:
            names.append(photdm.filter_name)
    return ", ".join(names)


def _extract_photcal_meta(volc: VOLightCurve, phot_col: str) -> dict:
    """Extracts photometric calibration metadata from a VOLightCurve column.

    Args:
        volc (VOLightCurve): Parsed lightcurve container.
        phot_col (str): Primary photometry column name.

    Returns:
        dict: Serialisable photcal GROUP metadata for CurveDash storage; without a
            calibration when ``_stored_calibration`` stores none.
    """
    photdm, _ = _stored_calibration(volc, phot_col)
    table_meta = volc.table.meta or {}
    return _serialise_photcal_group(photdm, table_meta)


def _time_column_to_jd_array(volc: VOLightCurve, time_col: str) -> np.ndarray:
    """Converts a VOLightCurve time column to absolute Julian Date values.

    Args:
        volc (VOLightCurve): Parsed lightcurve container.
        time_col (str): Column name holding epoch data.

    Returns:
        numpy.ndarray: Absolute JD values (may still need MJD offset correction).
    """
    col = volc.table[time_col]
    if hasattr(col, "jd"):
        jd_vals = np.asarray(col.jd, dtype=float)
    else:
        jd_vals = volc[time_col]
        if hasattr(jd_vals, "value"):
            jd_vals = jd_vals.value
        jd_vals = np.asarray(jd_vals, dtype=float)
    return jd_vals


def _absolute_jd_from_time_column(volc: VOLightCurve, time_col: str) -> np.ndarray:
    """Resolves display or relative time columns to absolute Julian Date.

    The declared time origin is added to the ``obs_time`` column (or to any column
    whose values are relative). Nothing is guessed: an undeclared origin is not
    replaced by zero, and small values are not taken for MJD.

    Args:
        volc (VOLightCurve): Parsed lightcurve container.
        time_col (str): Column name holding epoch data.

    Returns:
        numpy.ndarray: Absolute JD values.

    Raises:
        ValueError: If the values are still relative (below ``1e6``) after the
            declared origin is applied, because the origin is undeclared or does not
            make them absolute. The user must supply the origin.
    """
    jd_vals = _time_column_to_jd_array(volc, time_col)
    jd0_offset = volc.timesys.jd0
    relative = bool(np.nanmax(jd_vals) < 1e6)
    if jd0_offset is not None and (time_col == "obs_time" or (jd0_offset > 0 and relative)):
        jd_vals = jd_vals + jd0_offset
    if np.nanmax(jd_vals) < 1e6:
        raise ValueError(
            f"Time column '{time_col}' holds relative values and the time origin is "
            f"{'not declared' if jd0_offset is None else f'{jd0_offset} (not absolute)'}. "
            "Add the row '# JD0=<value>' to the file header (the Julian Date of time zero) "
            "and upload it again."
        )
    return jd_vals


def _order_series_by_absolute_jd(
    jd: np.ndarray,
    *series: np.ndarray | None,
) -> tuple[np.ndarray, ...]:
    """Stable-sorts absolute JD and aligned series into increasing time order.

    Skvo ingest boundary only (option B): ``volightcurve`` keeps file order;
    ``CurveDash`` construction reorders here so every upload / archive load
    that crosses ``volc_to_curvedash`` is monotonic in time.

    Args:
        jd (numpy.ndarray): Absolute Julian Dates.
        *series: Optional parallel arrays (photometry, errors, labels).
            ``None`` entries are returned as ``None``.

    Returns:
        tuple: ``(jd_sorted, *series_sorted)``.

    Raises:
        ValueError: If any JD is non-finite, or a series length mismatches.
    """
    jd_arr = np.asarray(jd, dtype=float)
    if jd_arr.ndim != 1:
        raise ValueError("Julian Date array must be one-dimensional.")
    if jd_arr.size == 0:
        return (jd_arr,) + tuple(series)
    if not np.all(np.isfinite(jd_arr)):
        bad = int(np.sum(~np.isfinite(jd_arr)))
        raise ValueError(
            f"Cannot sort lightcurve: {bad} non-finite Julian Date value(s)."
        )
    for index, arr in enumerate(series):
        if arr is None:
            continue
        other = np.asarray(arr)
        if other.shape[0] != jd_arr.shape[0]:
            raise ValueError(
                f"Series {index} length {other.shape[0]} does not match "
                f"Julian Date length {jd_arr.shape[0]}."
            )
    order = np.argsort(jd_arr, kind="mergesort")
    ordered_jd = jd_arr[order]
    ordered_series: list[np.ndarray | None] = []
    for arr in series:
        if arr is None:
            ordered_series.append(None)
        else:
            ordered_series.append(np.asarray(arr)[order])
    if not np.all(np.diff(ordered_jd) >= 0.0):
        raise ValueError("Internal error: Julian Date sort did not produce order.")
    if not np.array_equal(order, np.arange(order.size)):
        logger.info(
            "Reordered %s lightcurve row(s) by absolute Julian Date",
            int(ordered_jd.size),
        )
    else:
        logger.debug(
            "Lightcurve already ordered by Julian Date (%s rows)",
            int(ordered_jd.size),
        )
    return (ordered_jd, *ordered_series)


def _column_has_finite_value(volc: VOLightCurve, name: str) -> bool:
    """Returns whether a photometry column contains at least one finite value.

    Args:
        volc (VOLightCurve): Parsed lightcurve.
        name (str): Column name.

    Returns:
        bool: True when any cell is finite.
    """
    values = np.asarray(volc.table[name], dtype=float)
    return bool(np.isfinite(values).any())


def _photometry_columns_by_domain(volc: VOLightCurve) -> tuple[list[str], list[str]]:
    """Lists the magnitude and flux columns of a lightcurve table.

    Args:
        volc (VOLightCurve): Parsed lightcurve container.

    Returns:
        tuple[list[str], list[str]]: Magnitude column names and flux column
        names, in table order (a literal ``mag`` or ``flux`` column first).
    """
    mag_cols = []
    if "mag" in volc.table.colnames:
        mag_cols.append("mag")
    for name in get_mag_colnames(volc.table):
        if name not in mag_cols:
            mag_cols.append(name)
    flux_cols = []
    if "flux" in volc.table.colnames:
        flux_cols.append("flux")
    for name in get_flux_colnames(volc.table):
        if name not in flux_cols:
            flux_cols.append(name)
    return mag_cols, flux_cols


def _measured_values(volc: VOLightCurve) -> set[str] | None:
    """The values of the file's ``measure`` groups, or ``None`` when it declares none.

    Proposal 3.4, rule 5: the dependent variables are the values of the ``measure`` groups;
    ancillary members and columns in no group are not, whatever their unit.
    """
    if volc.measurements_from != "measure_groups":
        return None
    return {name for measurement in volc.measurements for name in measurement.values()}


PLAIN_MEANING_MAX = 60


def _plain_meaning(volc: VOLightCurve, name: str) -> str:
    """The first sentence of a column description when it is short, else ``""``."""
    text = (getattr(volc.table[name], "description", None) or "").strip()
    first = text.split(". ")[0].rstrip(".").strip()
    return first if 0 < len(first) <= PLAIN_MEANING_MAX else ""


def list_photometry_candidates(volc: VOLightCurve) -> list[dict]:
    """Lists the photometry columns the user may choose as the plotted series.

    Magnitude and flux columns are both offered. Columns without a single
    finite value are left out (they would give an empty curve). Background
    columns are not photometry columns and are never listed.

    Args:
        volc (VOLightCurve): Parsed lightcurve container.

    Returns:
        list[dict]: One dict per candidate with keys ``column`` (str),
        ``domain`` (``"mag"`` or ``"flux"``), ``unit`` (str, may be empty),
        ``filter`` (str, may be empty), ``default`` (bool, the column
        ``volc_to_curvedash`` uses when no choice is made) and ``meaning`` (str, the
        first sentence of the column description when short, may be empty). When the
        file declares ``measure`` groups, only their values are listed.
    """
    mag_cols, flux_cols = _photometry_columns_by_domain(volc)
    default_col = _resolve_photometry_column(volc)
    measured = _measured_values(volc)
    candidates = []
    for domain, columns in (("mag", mag_cols), ("flux", flux_cols)):
        for name in columns:
            if measured is not None and name not in measured:
                continue
            if not _column_has_finite_value(volc, name):
                continue
            unit = volc.table[name].unit
            candidates.append(
                {
                    "column": name,
                    "domain": domain,
                    "unit": str(unit) if unit is not None else "",
                    "filter": _filter_names(volc, name),
                    "default": name == default_col,
                    "meaning": _plain_meaning(volc, name),
                }
            )
    return candidates


def _error_link(volc: VOLightCurve, photometry: str) -> ColumnLink:
    """Asks volightcurve for the error column of a photometry column.

    The rules are volightcurve's (``docs/conventions.md`` there); nothing is paired here.

    Args:
        volc (VOLightCurve): Parsed lightcurve container.
        photometry (str): Photometry column.

    Returns:
        ColumnLink: The error column, or why none is known. A column without a flux or
        magnitude UCD has none.
    """
    try:
        return volc.error_link(photometry)
    except ValueError as exc:
        return ColumnLink(None, LINK_NONE, str(exc))


# Label choice meaning "no label column" (the default label is chosen with ``None``).
NO_LABEL = ""

# Why ``ColumnChoice.time`` is the time column it is.
TIME_CHOSEN = "chosen"  # the user picked it
TIME_LINKED = "linked"  # it is in the photometry column's own PHOTCAL group
TIME_ONLY = "only"  # the file has one time column
TIME_FIRST_OF_SEVERAL = "first_of_several"  # several, the file does not say which: the first is used

# Time column names accepted when no column has a ``time.epoch`` UCD.
_FALLBACK_TIME_NAMES = ("obs_time", "time", "jd", "mjd")


@dataclass(frozen=True)
class ColumnChoice:
    """The columns one page builds its lightcurve from, and what it could choose instead.

    Attributes:
        photometry (str): Plotted magnitude or flux column.
        error (str or None): Its uncertainty column (``VOLightCurve.error_link``), or the
            suggested one that the user accepted.
        time (str): Observation time column.
        time_reason (str): ``TIME_CHOSEN``, ``TIME_LINKED``, ``TIME_ONLY`` or
            ``TIME_FIRST_OF_SEVERAL`` (the page must say which column it used).
        label (str or None): Per-row label column, ``None`` for no label.
        photometry_candidates (list of dict): ``list_photometry_candidates``.
        time_candidates (list of str): Every time column.
        label_candidates (list of str): ``VOLightCurve.list_label_candidates``;
            the first is the default label.
        error_derived (str or None): When ``error`` was calculated by
            ``VOLightCurve.derive_mag_error`` (the file has no paired magnitude
            error), that column's description: how it was derived. ``None`` when
            ``error`` is a column of the file, or there is no error.
        error_missing (str or None): Why there is no error column, when there is none.
        error_suggested (str or None): Error column suggested from its name by
            ``volightcurve.suggested_error_pairs`` when the file does not say which error
            belongs to the photometry. Not used until the user accepts it.
        error_accepted (bool): ``error`` is such a suggestion, accepted by the user.
        time_problem (str or None): Why the time column is not settled by the file, when
            ``time_reason`` is ``TIME_FIRST_OF_SEVERAL``.
        error_large_rows (int): Rows with photometry whose calculated error exceeds
            ``DERIVED_ERROR_LARGE_MAG`` (0 when the error was not calculated).
    """

    photometry: str
    error: str | None
    time: str
    time_reason: str
    label: str | None
    photometry_candidates: list = field(default_factory=list)
    time_candidates: list = field(default_factory=list)
    label_candidates: list = field(default_factory=list)
    error_derived: str | None = None
    error_missing: str | None = None
    error_large_rows: int = 0
    error_suggested: str | None = None
    error_accepted: bool = False
    time_problem: str | None = None


# A calculated magnitude error above this (signal-to-noise below about 5) is reported:
# there the first-order formula means little (see ``VOLightCurve.derive_mag_error``).
DERIVED_ERROR_LARGE_MAG = 0.2

NO_ERROR_PAIRED = "No error column is paired with this photometry."


def _derive_error_column(
    volc: VOLightCurve, photometry: str, link: ColumnLink
) -> tuple[str | None, str | None, str | None, int]:
    """Calculates the error of a magnitude column that has none, through volightcurve.

    The calculation is ``VOLightCurve.derive_mag_error``: the host does no photometric
    arithmetic. The new column is appended to ``volc.table`` (the host's own freshly
    read copy), so later steps read it like a column of the file. A column of that
    name already in the file is never overwritten.

    Args:
        volc (VOLightCurve): Parsed lightcurve container (changed in place on success).
        photometry (str): Chosen photometry column, which has no paired error column.
        link (ColumnLink): Why it has none. When the file has errors but does not say which
            one it is, nothing is calculated.

    Returns:
        tuple: ``(error, description, missing, large_rows)``: the new column name and
        its description, or ``None`` for both and the reason in ``missing``; and the
        number of rows with photometry whose error exceeds ``DERIVED_ERROR_LARGE_MAG``.
    """
    no_error = f"{NO_ERROR_PAIRED} {link.reason}"
    if link.how == LINK_AMBIGUOUS or not is_mag_column(volc.table, photometry):
        return None, None, no_error, 0
    try:
        column = volc.derive_mag_error(photometry)
    except (ValueError, NotImplementedError) as exc:
        return None, None, f"{no_error} It cannot be calculated: {exc}", 0
    if column.name in volc.table.colnames:
        return None, None, (
            f"{NO_ERROR_PAIRED} A column {column.name!r} exists but is not paired with "
            f"{photometry!r}, so the calculated error is not used."
        ), 0
    volc.table.add_column(column)
    values = np.asarray(column, dtype=float)
    has_phot = ~_empty_cell_mask(volc.table[photometry])
    with np.errstate(invalid="ignore"):
        large = int((has_phot & np.isfinite(values) & (values > DERIVED_ERROR_LARGE_MAG)).sum())
    logger.info("Calculated %s for %s with volightcurve.", column.name, photometry)
    return column.name, column.description, None, large


def _empty_cell_mask(column) -> np.ndarray:
    """Boolean mask of empty cells of a column (all false when none is empty)."""
    empty = _empty_cells(column)
    return np.zeros(len(column), dtype=bool) if empty is None else empty


def _time_candidates(volc: VOLightCurve) -> list[str]:
    """Lists the time columns: by ``time.epoch`` UCD, else by a few known names.

    Args:
        volc (VOLightCurve): Parsed lightcurve container.

    Returns:
        list of str: Time column names, possibly empty.
    """
    time_cols = list(get_time_colnames(volc))
    if time_cols:
        return time_cols
    return [name for name in _FALLBACK_TIME_NAMES if name in volc.table.colnames][:1]


def choose_columns(
    volc: VOLightCurve,
    photometry: str | None = None,
    time: str | None = None,
    label: str | None = None,
    error: str | None = None,
) -> ColumnChoice:
    """Chooses the time, photometry, error and label columns, the same way on every page.

    Each argument left as ``None`` takes its default:

    * photometry: the first magnitude column with a finite value, else the first
      flux column (``_resolve_photometry_column``);
    * error: the column volightcurve links to the photometry (``error_link``);
      another column's errors are never borrowed. When the file does not say which error
      it is, there is none; ``error_missing`` says why and ``error_suggested`` may name one
      for the user to accept. A magnitude without one gets its
      error calculated by ``VOLightCurve.derive_mag_error`` when its calibration
      group allows it; the new column is appended to ``volc.table`` and
      ``error_derived`` says how it was derived, else ``error_missing`` says why
      there is none;
    * time: the column volightcurve links to the photometry (``time_link``: the one in
      its photcal group, else the only one); else the first of several, with
      ``time_reason`` and ``time_problem`` saying so;
    * label: the first of ``VOLightCurve.list_label_candidates``. ``NO_LABEL`` asks
      for no label.

    Args:
        volc (VOLightCurve): Parsed lightcurve container.
        photometry (str, optional): Photometry column picked by the user.
        time (str, optional): Time column picked by the user.
        label (str, optional): Label column picked by the user, or ``NO_LABEL``.
        error (str, optional): The suggested error column, accepted by the user. Only the
            column that volightcurve suggests for this photometry is allowed.

    Returns:
        ColumnChoice: The chosen columns and the candidates for each choice.

    Raises:
        ValueError: If the file has no time or photometry column, or a picked column
            is not one of the candidates.
    """
    photometry_candidates = list_photometry_candidates(volc)
    if photometry is None:
        photometry = _resolve_photometry_column(volc)
        if not photometry:
            raise ValueError("No photometry (flux or magnitude) column found in the uploaded file.")
    else:
        allowed = [c["column"] for c in photometry_candidates]
        if photometry not in allowed:
            raise ValueError(
                f"{photometry!r} is not a photometry column of this lightcurve; "
                f"available: {allowed}."
            )
    link = _error_link(volc, photometry)
    suggested = None
    if link.how == LINK_AMBIGUOUS:
        suggested = suggested_error_pairs(volc).get(photometry, {}).get("error")
    if error is not None and error != suggested:
        raise ValueError(f"{error!r} is not a suggested error column of {photometry!r}.")
    error_accepted = error is not None
    if error is None:
        error = link.column

    time_candidates = _time_candidates(volc)
    if not time_candidates:
        raise ValueError("No time column found in the uploaded file.")
    time_problem = None
    if time is not None:
        if time not in time_candidates:
            raise ValueError(
                f"{time!r} is not a time column of this lightcurve; available: {time_candidates}."
            )
        time_reason = TIME_CHOSEN
    else:
        try:
            time_link = volc.time_link(photometry)
        except ValueError as exc:
            time_link = ColumnLink(None, LINK_NONE, str(exc))
        if time_link.how == LINK_SAME_GROUP:
            time, time_reason = time_link.column, TIME_LINKED
        elif len(time_candidates) == 1:
            time, time_reason = time_candidates[0], TIME_ONLY
        else:
            time, time_reason = time_candidates[0], TIME_FIRST_OF_SEVERAL
            time_problem = time_link.reason

    label_candidates = volc.list_label_candidates()
    if label is None:
        label = label_candidates[0] if label_candidates else None
    elif label == NO_LABEL:
        label = None
    elif label not in label_candidates:
        raise ValueError(
            f"{label!r} is not a label column of this lightcurve; available: {label_candidates}."
        )

    error_derived, error_missing, error_large_rows = None, None, 0
    if error is None:
        error, error_derived, error_missing, error_large_rows = _derive_error_column(
            volc, photometry, link
        )

    return ColumnChoice(
        photometry=photometry,
        error=error,
        time=time,
        time_reason=time_reason,
        label=label,
        photometry_candidates=photometry_candidates,
        time_candidates=time_candidates,
        label_candidates=label_candidates,
        error_derived=error_derived,
        error_missing=error_missing,
        error_large_rows=error_large_rows,
        error_suggested=None if error_accepted else suggested,
        error_accepted=error_accepted,
        time_problem=time_problem,
    )


def drop_rows_empty_in_choice(volc: VOLightCurve, choice: ColumnChoice) -> tuple[int, int]:
    """Drops the rows with no value in the chosen time or the chosen photometry column.

    Only the chosen columns count: in a Gaia file with all bands, choosing ``bp_mag``
    drops the transits without a BP measurement, and choosing ``g_mag`` drops none.
    Empty errors and labels do not drop a row. The counts are stored on ``volc``
    (``ROWS_WITHOUT_TIME_ATTR``, ``ROWS_WITHOUT_PHOTOMETRY_ATTR``, with the column
    names in ``ROWS_SKIPPED_COLUMNS_ATTR``) for the page message. A row with neither is counted once, as a row without a time.

    Args:
        volc (VOLightCurve): Freshly read lightcurve (changed in place).
        choice (ColumnChoice): Result of ``choose_columns`` for ``volc``.

    Returns:
        tuple of int: Rows dropped for no time, rows dropped for no photometry.

    Raises:
        PipeException: When no row has both a time and a photometry value.
    """
    n_rows = len(volc.table)
    no_time = _empty_cells(volc.table[choice.time])
    no_phot = _empty_cells(volc.table[choice.photometry])
    no_time = np.zeros(n_rows, dtype=bool) if no_time is None else no_time
    no_phot = np.zeros(n_rows, dtype=bool) if no_phot is None else no_phot & ~no_time
    n_no_time, n_no_phot = int(no_time.sum()), int(no_phot.sum())
    setattr(volc, ROWS_WITHOUT_TIME_ATTR, n_no_time)
    setattr(volc, ROWS_WITHOUT_PHOTOMETRY_ATTR, n_no_phot)
    setattr(volc, ROWS_SKIPPED_COLUMNS_ATTR, {"time": choice.time, "photometry": choice.photometry})
    bad = no_time | no_phot
    if n_rows and bad.all():
        raise PipeException(
            f"No row has both a time in {choice.time!r} and a value in {choice.photometry!r}."
        )
    if bad.any():
        volc.table.remove_rows(np.flatnonzero(bad))
        logger.info(
            "Dropped %d row(s) without a time (%s) and %d without photometry (%s).",
            n_no_time, choice.time, n_no_phot, choice.photometry,
        )
    return n_no_time, n_no_phot


def _resolve_photometry_column(volc: VOLightCurve) -> str | None:
    """Finds the primary photometry column in an ingested table.

    Prefers a magnitude column that still has a finite value. If magnitude is
    entirely NaN and flux is not, flux is selected.

    Args:
        volc (VOLightCurve): Parsed lightcurve container.

    Returns:
        str or None: Column name for flux or magnitude values.
    """
    mag_cols, flux_cols = _photometry_columns_by_domain(volc)

    finite_mag = [name for name in mag_cols if _column_has_finite_value(volc, name)]
    finite_flux = [name for name in flux_cols if _column_has_finite_value(volc, name)]
    if finite_mag:
        return finite_mag[0]
    if finite_flux:
        return finite_flux[0]
    if "phot" in volc.table.colnames and _column_has_finite_value(volc, "phot"):
        return "phot"
    if mag_cols:
        return mag_cols[0]
    if flux_cols:
        return flux_cols[0]
    if "phot" in volc.table.colnames:
        return "phot"
    return None


def _apply_tabular_meta_to_curvedash(lcd, meta: dict) -> None:
    """Maps ECSV header metadata onto ``CurveDash`` without inventing PhotCal.

    Filter *name* may be copied from the header. An IVOA ``filter_identifier``
    and photometric zero points are left as they came from the ``VOLightCurve``.

    Args:
        lcd (CurveDash): Target instance to mutate in place.
        meta (dict): Table metadata read from an ECSV header.
    """
    if meta.get("pipeline"):
        lcd.metadata["authors"] = _parse_list_meta(meta["pipeline"])
    if meta.get("method"):
        lcd.metadata["flux_origins"] = _parse_list_meta(meta["method"])
    if meta.get("filter"):
        lcd.metadata.setdefault("photcal", {})
        lcd.metadata["photcal"][PHOTCAL_KEY_FILTER_NAME] = str(meta["filter"])
    for key in ("ra", "dec", "period", "name"):
        if meta.get(key) is not None:
            lcd.metadata[key] = meta[key]


METADATA_KEY_PHOTOMETRY_SOURCE = "photometry_source"


def _photometry_source_meta(
    volc: VOLightCurve,
    phot_col: str,
    err_col: str | None,
    *,
    kept: list[str | None],
    error_derived: str | None = None,
    error_accepted: bool = False,
) -> dict:
    """Records which source column became the plotted photometry series.

    ``CurveDash`` keeps one photometry series under the generic name ``flux``
    or ``mag``; this record says where it came from and what was left out, so
    an export can state it.

    Args:
        volc (VOLightCurve): Parsed lightcurve container.
        phot_col (str): Source photometry column that was used.
        err_col (str, optional): Source error column that was used.
        kept (list[str | None]): Source columns carried into ``CurveDash``.
        error_derived (str, optional): Description of ``err_col`` when volightcurve
            calculated it (``ColumnChoice.error_derived``).
        error_accepted (bool): The user accepted ``err_col``, suggested from its name.

    Returns:
        dict: JSON-serialisable record with ``column``, ``unit``, ``filter``,
        ``error_column``, ``error_derived`` (empty when the error is a column of the
        file), ``error_accepted``, ``omitted_columns`` and ``calibrations_not_used`` (see
        ``_stored_calibration``).
    """
    unit = volc.table[phot_col].unit
    used, not_used = _stored_calibration(volc, phot_col)
    choice = _calibration_choice(volc, phot_col) or {"chosen": None, "how": ""}
    chosen = choice["chosen"]
    kept_set = {str(c) for c in kept if c}
    return {
        "column": str(phot_col),
        "unit": str(unit) if unit is not None else "",
        "filter": _filter_names(volc, phot_col),
        # The chosen calibration (``_calibration_choice``), stored or not, and how it was chosen.
        "calibration_chosen": _summary(chosen) if chosen is not None else {},
        "calibration_how": choice["how"],
        # Set only when the column has several calibrations and the chosen one was stored.
        "calibration_used": (
            _calibration_label(_summary(chosen)) if used is not None and not_used else ""
        ),
        "calibrations_not_used": not_used,
        "error_column": str(err_col) if err_col else "",
        "error_derived": str(error_derived) if error_derived else "",
        "error_accepted": bool(error_accepted),
        "omitted_columns": [c for c in volc.table.colnames if c not in kept_set],
    }


def calibration_message(meta: dict | None) -> str | None:
    """A few words on the calibration of the photometry column (``_calibration_choice``).

    The sense only; the "?" of the column controls explains the choice, the export note
    names the calibrations.

    Args:
        meta (dict, optional): ``CurveDash.metadata``.

    Returns:
        str or None: The line, or ``None`` when the column has one calibration that is used.
    """
    source = (meta or {}).get(METADATA_KEY_PHOTOMETRY_SOURCE) or {}
    not_used = source.get("calibrations_not_used") or []
    if not not_used:
        return None
    if source.get("calibration_how") == "several_main":
        return "Several main calibrations: not converted"
    kind = (source.get("calibration_chosen") or {}).get("zero_point_type") or "Chosen"
    if source.get("calibration_used"):
        return f"{kind} calibration used"
    return f"{kind} calibration: not converted"


def photometry_source_description(meta: dict, original: str | None) -> str | None:
    """Builds the table description: the source text first, our processing note last.

    The source description is kept exactly as the file declared it. After it comes
    one sentence block, labelled as a processing note, that says which source column
    is kept and which are not included (the source text may claim that all columns
    are issued). A processing note left by an earlier export of the same product is
    replaced, so notes do not pile up.

    Args:
        meta (dict): ``CurveDash.metadata``.
        original (str, optional): Table description declared by the source product.

    Returns:
        str or None: Source text followed by the processing note; only the note when
        there is no source text; ``original`` unchanged when the metadata holds no
        photometry-source record.
    """
    source = meta.get(METADATA_KEY_PHOTOMETRY_SOURCE)
    if not source:
        return original
    details = [part for part in (source.get("unit"), source.get("filter")) if part]
    note = f"{PROCESSING_NOTE_LABEL} this file holds one photometry series: column '{source['column']}'"
    if details:
        note += f" ({', '.join(details)})"
    note += " of the source product"
    if source.get("error_column") and source.get("error_derived"):
        note += (
            f", with its uncertainty '{source['error_column']}' calculated by volightcurve "
            "(not a column of the source product; its description says how)"
        )
    elif source.get("error_column"):
        note += f", with its uncertainty from column '{source['error_column']}'"
        if source.get("error_accepted"):
            note += (
                " (chosen by the user from the column names: the source product does not say "
                "which uncertainty belongs to this column)"
            )
    note += "."
    not_used = source.get("calibrations_not_used") or []
    if not_used:
        named = "; ".join(
            " ".join(part for part in (item.get("zero_point_type"), item.get("identifier")) if part)
            or "unnamed"
            for item in not_used
        )
        how = CALIBRATION_HOW.get(source.get("calibration_how") or "", "")
        if source.get("calibration_used"):
            note += (
                f" The source product gives this column {len(not_used) + 1} calibrations; "
                f"{source['calibration_used']} is used here ({how}), since this file keeps one "
                f"Pogson calibration; not kept: {named}."
            )
        elif source.get("calibration_how") == "several_main":
            note += (
                f" The source product gives this column {len(not_used)} calibrations ({named}) "
                "and marks several as main; none was used."
            )
        else:
            chosen = _calibration_label(source.get("calibration_chosen") or {})
            note += (
                f" The source product gives this column {len(not_used)} calibration(s) ({named}); "
                f"none was used: the chosen one, {chosen}{f' ({how})' if how else ''}, is not "
                "Pogson, the one kind this file keeps."
            )
    omitted = source.get("omitted_columns") or []
    if omitted:
        note += f" Other columns of the source product are not included: {', '.join(omitted)}."
    kept = (original or "").split(PROCESSING_NOTE_LABEL)[0].strip()
    return f"{kept}\n\n{note}" if kept else note


def volc_to_curvedash(
    volc: VOLightCurve,
    filename: str,
    preserve_photcal: bool = True,
    primary_col: str | None = None,
    choice: ColumnChoice | None = None,
):
    """Converts a VOLightCurve instance into a CurveDash instance.

    Resolves columns, reconstructs absolute Julian dates from ``obs_time`` and
    ``TIMESYS/@timeorigin`` (MJD + offset), and stores photometry in its native
    domain (magnitude or flux) without conversion. PhotCal is copied from the
    ``VOLightCurve`` photometry column (including MAG0-promoted ``.dat``
    calibration). ECSV header fields are merged afterwards; they do not wipe
    zero points.

    Rows are stable-sorted by absolute Julian Date before ``CurveDash`` is
    built (Skvo ingest boundary; file order in ``volightcurve`` is unchanged).

    Args:
        volc (VOLightCurve): The parsed Virtual Observatory lightcurve.
        filename (str): The name of the uploaded file.
        preserve_photcal (bool): Unused; kept for call-site compatibility.
            PhotCal is always taken from ``volc``.
        primary_col (str, optional): Photometry column chosen by the user. It
            must be one of ``list_photometry_candidates``; its error column is
            the one volightcurve links to it. ``None`` takes the default column.
        choice (ColumnChoice, optional): Result of ``choose_columns``; when given it
            sets the time, photometry, error and label columns (``primary_col`` is
            then ignored), and ``label=None`` means no label.

    Returns:
        CurveDash: The populated CurveDash instance.

    Raises:
        ValueError: If no time or photometry column is found, or
            ``primary_col`` is not a photometry column of ``volc``.
    """
    from skvo_veb.utils.curve_dash import CurveDash

    _ = preserve_photcal
    if choice is not None:
        return _volc_to_curvedash_with(
            volc, filename, choice.time, choice.photometry, choice.error,
            choice.label, use_sector_label=not choice.label_candidates,
            error_derived=choice.error_derived,
            error_accepted=choice.error_accepted,
        )
    time_cols = get_time_colnames(volc)
    if not time_cols:
        for name in ['obs_time', 'time', 'jd', 'mjd']:
            if name in volc.table.colnames:
                time_cols = [name]
                break
    if not time_cols:
        raise ValueError("No time column found in the uploaded file.")

    time_col = time_cols[0]

    if primary_col is None:
        phot_col = _resolve_photometry_column(volc)
        if not phot_col:
            raise ValueError("No photometry (flux or magnitude) column found in the uploaded file.")
    else:
        allowed = [c["column"] for c in list_photometry_candidates(volc)]
        if primary_col not in allowed:
            raise ValueError(
                f"{primary_col!r} is not a photometry column of this lightcurve; "
                f"available: {allowed}."
            )
        phot_col = primary_col

    link = _error_link(volc, phot_col)
    err_col = link.column
    if err_col is None:
        logger.warning("No error column for photometry column %r: %s", phot_col, link.reason)
    label_cols = get_label_colnames(volc.table)
    return _volc_to_curvedash_with(
        volc, filename, time_col, phot_col, err_col,
        label_cols[0] if label_cols else None, use_sector_label=True,
    )


def _volc_to_curvedash_with(
    volc: VOLightCurve,
    filename: str,
    time_col: str,
    phot_col: str,
    err_col: str | None,
    label_col: str | None,
    *,
    use_sector_label: bool,
    error_derived: str | None = None,
    error_accepted: bool = False,
):
    """Builds the ``CurveDash`` from the columns ``volc_to_curvedash`` settled on.

    Args:
        volc (VOLightCurve): The parsed lightcurve.
        filename (str): The name of the uploaded file.
        time_col (str): Time column.
        phot_col (str): Photometry column.
        err_col (str or None): Its error column; ``None`` gives NaN errors (no uncertainty).
        label_col (str or None): Label column, or ``None``.
        use_sector_label (bool): Without a label column, label every row with the
            single TESS sector in the table metadata, if there is one.
        error_derived (str, optional): Description of ``err_col`` when volightcurve
            calculated it; kept in the photometry-source record for export.
        error_accepted (bool): The user accepted ``err_col``, suggested from its name;
            kept in the same record.

    Returns:
        CurveDash: The populated CurveDash instance.
    """
    from skvo_veb.utils.curve_dash import CurveDash

    jd_absolute = _absolute_jd_from_time_column(volc, time_col)
    phot_vals = volc[phot_col]
    if hasattr(phot_vals, 'value'):
        phot_vals = phot_vals.value

    meta = volc.table.meta or {}
    is_mag = is_mag_column(volc.table, phot_col)
    photcal_meta = _extract_photcal_meta(volc, phot_col)

    if err_col:
        err_vals = volc[err_col]
        if hasattr(err_vals, 'value'):
            err_vals = err_vals.value
    else:
        err_vals = np.full(np.shape(phot_vals), np.nan, dtype=float)  # no error: NaN, not 0.0

    label_ucd = None
    if label_col:
        label_meta = volc.table[label_col].info.meta or {}
        label_ucd = label_meta.get("ucd") or DEFAULT_LABEL_UCD
    if label_col:
        label_vals = volc[label_col]
        if hasattr(label_vals, 'value'):
            label_vals = label_vals.value
    else:
        label_vals = None
        sectors_meta = _parse_list_meta(meta.get('sectors')) if use_sector_label else None
        if sectors_meta and len(sectors_meta) == 1:
            try:
                sector_id = int(sectors_meta[0])
                label_vals = np.full(len(phot_vals), sector_id, dtype=np.uint8)
            except ValueError:
                label_vals = None
    jd_absolute, phot_vals, err_vals, label_vals = _order_series_by_absolute_jd(
        jd_absolute, phot_vals, err_vals, label_vals
    )
    target_name = meta.get('name') or Path(filename).stem
    if target_name.startswith("TESS_"):
        target_name = target_name[5:]

    if "lookup_name" in meta:
        lookup_name = meta.get("lookup_name") or ""
    else:
        lookup_name = target_name

    absolute_epoch = None
    if meta.get("epoch") is not None:
        try:
            absolute_epoch = volc.get_epoch_jd()
        except ValueError as exc:
            raise PipeException(str(exc)) from exc

    common_kwargs = dict(
        name=target_name,
        lookup_name=lookup_name,
        jd=jd_absolute,
        label=label_vals,
        time_unit="d",
        timescale=(volc.timesys.timescale.lower() if volc.timesys.timescale else None),
        photcal=photcal_meta,
        period=meta.get('period'),
        epoch=absolute_epoch,
        period_unit="d",
    )

    if is_mag:
        lcd = CurveDash(
            **common_kwargs,
            mag=phot_vals,
            mag_err=err_vals,
            mag_unit=str(volc.table[phot_col].unit or "mag"),
            active_domain=DOMAIN_MAG,
        )
    else:
        lcd = CurveDash(
            **common_kwargs,
            flux=phot_vals,
            flux_err=err_vals,
            flux_unit=to_internal(volc.table[phot_col].unit),
            active_domain=DOMAIN_FLUX,
        )

    if label_col:
        lcd.metadata["label_column_name"] = label_col
        lcd.metadata["label_column_ucd"] = label_ucd or DEFAULT_LABEL_UCD
    lcd.metadata['ra'] = meta.get('ra')
    lcd.metadata['dec'] = meta.get('dec')
    lcd.metadata[METADATA_KEY_PHOTOMETRY_SOURCE] = _photometry_source_meta(
        volc,
        phot_col,
        err_col,
        kept=[time_col, phot_col, err_col, label_col],
        error_derived=error_derived,
        error_accepted=error_accepted,
    )
    for key in ("facility_name", "instrument_name", "lookup_name", "ztf_oid", "user_search_target"):
        if key in meta:
            lcd.metadata[key] = meta.get(key)
    lcd.metadata[METADATA_KEY_VO_ENVELOPE] = _extract_vo_envelope_meta(volc, filename=filename)
    lcd.metadata[METADATA_KEY_READINESS] = readiness_report(volc, phot_col)
    narrative = narrative_file_comments(
        (volc.table.meta or {}).get("comments"),
        colnames=list(volc.table.colnames),
    )
    if narrative:
        lcd.metadata[METADATA_KEY_FILE_COMMENTS] = narrative
    for key in ('authors', 'sectors', 'flux_origins'):
        if key in meta:
            lcd.metadata[key] = _parse_list_meta(meta[key])
    _apply_tabular_meta_to_curvedash(lcd, meta)
    if absolute_epoch is not None:
        lcd.epoch = absolute_epoch
    for key in ('cutout_source', 'mask_mode'):
        if key in meta:
            lcd.metadata[key] = meta[key]
    if meta.get('cutout_source') or meta.get('mask_mode'):
        from skvo_veb.utils.mission_config import tess as tess_mission

        tess_mission.apply_upload_cutout_metadata(lcd)
        title = tess_mission.build_cutout_title(lcd)
    else:
        envelope = lcd.metadata.get(METADATA_KEY_VO_ENVELOPE) or {}
        title = envelope.get(VO_ENVELOPE_KEY_LIGHTCURVE_TITLE) or build_curvedash_title(lcd)
    lcd.title = title
    lcd.metadata['title'] = title

    return lcd


def valid_photometry_row_mask(lcd) -> np.ndarray:
    """Returns rows with meaningful photometry in the lightcurve's active domain.

    Only the primary photometry column (``flux`` or ``mag``) is evaluated. Rows
    with masked, null, or non-finite photometry are excluded. Missing or invalid
    uncertainty values do not affect retention.

    Args:
        lcd (CurveDash): Application lightcurve instance.

    Returns:
        numpy.ndarray: Boolean mask — ``True`` where the row should be kept.

    Raises:
        PipeException: When the lightcurve is empty or the photometry column is missing.
    """
    from skvo_veb.utils.curve_dash import CurveDash

    if not isinstance(lcd, CurveDash) or lcd.lightcurve is None:
        raise PipeException("Cannot evaluate photometry rows on an empty CurveDash instance.")

    phot_col = "mag" if lcd.active_domain == DOMAIN_MAG else "flux"
    if phot_col not in lcd.lightcurve.columns:
        raise PipeException(
            f"Active domain {lcd.active_domain!r} is missing expected column {phot_col!r}."
        )

    series = lcd.lightcurve[phot_col]
    if len(series) == 0:
        return np.array([], dtype=bool)

    raw = series.to_numpy()
    array_mask = (
        np.ma.getmaskarray(raw)
        if isinstance(raw, np.ma.MaskedArray)
        else np.zeros(len(raw), dtype=bool)
    )
    numeric = pd.to_numeric(series, errors="coerce").to_numpy(dtype=float)
    return (~array_mask) & np.isfinite(numeric)


def _append_export_label_column(tab: Table, lcd, values) -> None:
    """Adds per-epoch label values under the source column name.

    ``CurveDash`` stores the values in a column called ``label``. Export uses
    ``metadata['label_column_name']`` so a file column such as ``authorrr``
    is not renamed, and writes the stored label UCD.

    Args:
        tab (astropy.table.Table): Export table being built.
        lcd: CurveDash with optional label-column metadata.
        values: Label cells aligned with the kept rows.
    """
    meta = lcd.metadata or {}
    name = meta.get("label_column_name") or "label"
    if name in tab.colnames:
        return
    tab[name] = values
    ucd = meta.get("label_column_ucd") or DEFAULT_LABEL_UCD
    if tab[name].info.meta is None:
        tab[name].info.meta = {}
    tab[name].info.meta["ucd"] = str(ucd)


def _has_uncertainty(phot_err, keep: np.ndarray) -> bool:
    """True when the exported rows have at least one finite uncertainty.

    An error column with no finite value says nothing, so export leaves it out;
    a file without an error column reads back the same way (no uncertainty).

    Args:
        phot_err (pandas.Series or None): ``CurveDash.phot_err``.
        keep (numpy.ndarray): Boolean mask of the exported rows.

    Returns:
        bool: Whether to write the error column.
    """
    if phot_err is None:
        return False
    values = pd.to_numeric(pd.Series(phot_err.values[keep]), errors="coerce").to_numpy(dtype=float)
    return bool(np.isfinite(values).any())


def _describe_derived_error(column, lcd) -> None:
    """Gives an exported error column the description of a calculated error.

    Only while the lightcurve is still in magnitudes, the domain the error was
    calculated in; after a conversion to flux the values are no longer that column.

    Args:
        column (astropy.table.Column): Exported error column (changed in place).
        lcd (CurveDash): The exported lightcurve.
    """
    source = (lcd.metadata or {}).get(METADATA_KEY_PHOTOMETRY_SOURCE) or {}
    if source.get("error_derived") and lcd.active_domain == DOMAIN_MAG:
        column.description = source["error_derived"]


def curvedash_to_table(lcd) -> Table:
    """Extracts a standards-oriented Astropy Table from a CurveDash instance.

    Strips application-only columns (``selected``, ``perm_index``, ``phase``) and
    maps the active photometric domain to ``obs_time``, ``phot``, and ``flux_error``.
    ``flux_error`` is left out when no exported row has a finite uncertainty.
    ``obs_time`` is written in Modified Julian Date (MJD = JD - ``JD_TO_MJD``);
    the VOTable ``TIMESYS/@timeorigin`` must carry the same offset.

    Args:
        lcd (CurveDash): Application lightcurve state container.

    Returns:
        astropy.table.Table: Clean table suitable for ``write_vo_lightcurve``.
    """
    from skvo_veb.utils.curve_dash import CurveDash

    if not isinstance(lcd, CurveDash) or lcd.lightcurve is None:
        raise PipeException('Cannot export an empty CurveDash instance.')

    keep = valid_photometry_row_mask(lcd)
    if not keep.any():
        raise PipeException(
            "Cannot export: no rows with valid photometry in the active domain."
        )

    t_out = Table()
    t_out['obs_time'] = lcd.jd.values[keep] - JD_TO_MJD
    t_out['phot'] = lcd.phot.values[keep]
    if _has_uncertainty(lcd.phot_err, keep):
        t_out['flux_error'] = lcd.phot_err.values[keep]
        _describe_derived_error(t_out['flux_error'], lcd)

    if lcd.label is not None and "label" in lcd.lightcurve.columns:
        _append_export_label_column(t_out, lcd, lcd.lightcurve["label"].values[keep])

    phot_unit = lcd.phot_unit
    if phot_unit:
        unit = _export_column_unit(phot_unit)
        t_out['phot'].unit = unit
        if 'flux_error' in t_out.colnames:
            t_out['flux_error'].unit = unit

    meta_export = {}
    if lcd.metadata:
        for key in (
            'ra', 'dec', 'period', 'sectors', 'flux_origins', 'authors', 'name',
            'cutout_source', 'mask_mode', 'flux_correction',
        ):
            if lcd.metadata.get(key) is not None:
                meta_export[key] = lcd.metadata[key]
        exported_epoch = export_absolute_jd_as_time_offset(
            lcd.metadata.get("epoch"),
            timeorigin=JD_TO_MJD,
        )
        if exported_epoch is not None:
            meta_export["epoch"] = exported_epoch
    if lcd.title:
        meta_export['title'] = lcd.title
    elif lcd.name:
        meta_export['name'] = lcd.name
    if meta_export:
        t_out.meta = meta_export

    assign_photometry_column_semantics(
        t_out,
        phot_col="phot",
        error_col="flux_error",
        force_magnitude=(lcd.active_domain == DOMAIN_MAG),
    )
    return t_out


def apply_phot_domain_view(lcd, show_magnitude: bool) -> list[str]:
    """Converts the stored lightcurve to flux or magnitude view in place.

    Does **not** invent or rewrite photcal. Uses
    :func:`~skvo_veb.utils.photcal_coherence.inspect_curve_photcal` and raises
    :class:`~skvo_veb.utils.my_tools.PipeException` when the ZP pair is missing
    or units are incoherent. Passband-only / uncalibrated curves stay honest.

    Nothing is invented anywhere: suggested values reach the photcal only when
    the user presses the fill button in the Processor form.

    Args:
        lcd (CurveDash): Cached lightcurve to mutate.
        show_magnitude (bool): When true, convert to magnitude domain.

    Returns:
        list[str]: Always empty (API compatibility). Failures raise instead of
            inventing zero points.

    Raises:
        PipeException: If conversion is requested but photcal is incomplete or
            unit-incoherent.
    """
    from skvo_veb.utils.photcal_coherence import (
        format_photcal_warning_message,
        inspect_curve_photcal,
    )

    want_mag = bool(show_magnitude)
    if want_mag and lcd.active_domain == DOMAIN_MAG:
        return []
    if not want_mag and lcd.active_domain == DOMAIN_FLUX:
        return []

    problems = inspect_curve_photcal(lcd)
    if problems:
        text = format_photcal_warning_message(problems) or problems[0]
        raise PipeException(text)

    if want_mag:
        lcd.convert_to_mag()
    else:
        lcd.convert_to_flux()
    return []


def curvedash_to_tabular_table(lcd) -> Table:
    """Builds a plain tabular export table with JD and active photometry columns.

    Omits application-only columns (``phase``, ``selected``, ``perm_index``).
    Uses explicit ``mag``/``mag_err`` or ``flux``/``flux_err`` names (Ticket 8
    Phase 2b) — never ambiguous ``phot``/``flux_error``. The error column is left
    out when no exported row has a finite uncertainty.

    Args:
        lcd (CurveDash): Application lightcurve state container.

    Returns:
        astropy.table.Table: Data columns suitable for CSV, DAT, or ECSV export.
    """
    from skvo_veb.utils.curve_dash import CurveDash

    if not isinstance(lcd, CurveDash) or lcd.lightcurve is None:
        raise PipeException('Cannot export an empty CurveDash instance.')

    keep = valid_photometry_row_mask(lcd)
    if not keep.any():
        raise PipeException(
            "Cannot export: no rows with valid photometry in the active domain."
        )

    is_mag = lcd.active_domain == DOMAIN_MAG
    phot_name = "mag" if is_mag else "flux"
    err_name = "mag_err" if is_mag else "flux_err"

    tab = Table()
    tab["jd"] = lcd.jd.values[keep]
    tab[phot_name] = lcd.phot.values[keep]
    if _has_uncertainty(lcd.phot_err, keep):
        tab[err_name] = lcd.phot_err.values[keep]
        _describe_derived_error(tab[err_name], lcd)

    phot_unit = lcd.phot_unit
    if phot_unit or is_mag:
        unit = u.mag if is_mag else _export_column_unit(phot_unit)
        tab[phot_name].unit = unit
        if err_name in tab.colnames:
            tab[err_name].unit = unit

    if lcd.label is not None and "label" in lcd.lightcurve.columns:
        labels = lcd.lightcurve["label"].values[keep]
        if any(
            v is not None and str(v).strip() and str(v).lower() != "none"
            for v in labels
        ):
            _append_export_label_column(tab, lcd, labels)

    assign_photometry_column_semantics(
        tab,
        phot_col=phot_name,
        error_col=err_name,
        force_magnitude=is_mag,
    )
    return tab


def export_file_extension(table_format: str) -> str:
    """Returns the download filename extension for an export format identifier.

    Args:
        table_format (str): Export format value from the UI or ``export_curvedash``.

    Returns:
        str: File extension without a leading dot.
    """
    if is_votable_export_format(table_format):
        return "vot"
    from skvo_veb.utils.curve_dash import CurveDash

    return CurveDash.get_file_extension(table_format)


def _extract_vo_envelope_meta(volc: VOLightCurve, *, filename: str) -> dict:
    """Captures TIMESYS and VOTable envelope fields for later mission-blind export.

    Ingested ``TIMESYS/@timeorigin`` is stored as ``source_timeorigin`` for
    provenance only. Export always writes ``obs_time`` in MJD via
    ``curvedash_to_table`` and therefore uses ``JD_TO_MJD`` as ``timeorigin``.

    Args:
        volc (VOLightCurve): Parsed provider fetch product.
        filename (str): Bridge filename stem used during ingest.

    Returns:
        dict: JSON-serialisable envelope metadata for ``CurveDash.metadata``.
    """
    table_meta = volc.table.meta or {}
    envelope: dict[str, str | float] = {}

    timesys = volc.timesys
    if timesys is not None:
        if timesys.timescale:
            envelope["timescale"] = str(timesys.timescale).upper()
        if timesys.refposition:
            envelope["refposition"] = str(timesys.refposition).upper()
        if timesys.timeorigin is not None:
            envelope["source_timeorigin"] = float(timesys.timeorigin)

    table_name = table_meta.get("lightcurve_title") or table_meta.get("name") or table_meta.get("ID")
    if table_name and str(table_name).strip():
        title_text = str(table_name).strip()
    else:
        title_text = sanitize_filename(Path(filename).stem)
    envelope[VO_ENVELOPE_KEY_TABLE_NAME] = title_text
    envelope[VO_ENVELOPE_KEY_LIGHTCURVE_TITLE] = title_text

    description = table_meta.get("description")
    if description and str(description).strip():
        envelope[VO_ENVELOPE_KEY_TABLE_DESCRIPTION] = str(description).strip()
    if volc.votable_description:
        envelope[VO_ENVELOPE_KEY_VOTABLE_DESCRIPTION] = volc.votable_description
    if volc.infos:
        envelope[VO_ENVELOPE_KEY_INFOS] = [dict(entry) for entry in volc.infos]

    publication_id = table_meta.get("bibcode") or table_meta.get("publication_id")
    if publication_id and str(publication_id).strip():
        envelope[VO_ENVELOPE_KEY_PUBLICATION_ID] = str(publication_id).strip()

    for key in ("facility_name", "instrument_name"):
        if key in table_meta:
            envelope[key] = table_meta.get(key)

    creator = table_meta.get("creator")
    if creator:
        envelope["creator"] = str(creator)

    coosys = volc.coosys
    if coosys is not None and coosys.system:
        envelope["coosys_id"] = str(coosys.coosys_id or "system")
        envelope["coosys_system"] = str(coosys.system)
        if coosys.epoch is not None:
            envelope["coosys_epoch"] = coosys.epoch

    return envelope


def _curvedash_to_export_volc(lcd) -> VOLightCurve:
    """Assembles one ``VOLightCurve`` from CurveDash for every export format.

    Photcal, narrative ``file_comments``, and ``vo_envelope`` provenance are
    copied onto the product. Format-specific encoding happens only in
    ``write_lightcurve``.

    Args:
        lcd (CurveDash): Application lightcurve state.

    Returns:
        VOLightCurve: Product ready for ``write_lightcurve``.
    """
    tab = curvedash_to_tabular_table(lcd)
    meta = lcd.metadata or {}
    if tab.meta is None:
        tab.meta = {}
    for key in (
        "ra",
        "dec",
        "sectors",
        "flux_origins",
        "authors",
        "name",
        "cutout_source",
        "mask_mode",
        "flux_correction",
        "title",
    ):
        if meta.get(key) is not None:
            tab.meta[key] = meta[key]
    if lcd.name and tab.meta.get("name") is None:
        tab.meta["name"] = lcd.name
    if lcd.title and tab.meta.get("title") is None:
        tab.meta["title"] = lcd.title
    envelope = dict(meta.get(METADATA_KEY_VO_ENVELOPE) or {})
    if meta.get(METADATA_KEY_PHOTOMETRY_SOURCE):
        # The source description may claim that all columns are issued.
        envelope[VO_ENVELOPE_KEY_TABLE_DESCRIPTION] = photometry_source_description(
            meta, envelope.get(VO_ENVELOPE_KEY_TABLE_DESCRIPTION)
        )
    if envelope:
        tab.meta["vo_envelope"] = envelope

    photcal = meta.get("photcal") or {}
    free_comments = meta.get(METADATA_KEY_FILE_COMMENTS) or None
    period = meta.get("period")
    epoch = meta.get("epoch")
    # CurveDash defaults epoch to DEFAULT_EPOCH_JD for UI folding; do not write
    # that filler as file EPOCH when no period/ephemeris was supplied.
    if (
        epoch is not None
        and period is None
        and float(epoch) == float(DEFAULT_EPOCH_JD)
    ):
        epoch = None
    volc = assemble_volightcurve(
        tab,
        timeorigin=0.0,
        period=period,
        epoch=epoch,
        filter_id=photcal.get(PHOTCAL_KEY_FILTER_IDENTIFIER),
        filter_name=photcal.get(PHOTCAL_KEY_FILTER_NAME),
        zp_flux=photcal.get(PHOTCAL_KEY_ZP_FLUX),
        zp_flux_unit=photcal.get(PHOTCAL_KEY_ZP_FLUX_UNIT),
        zp_mag=photcal.get(PHOTCAL_KEY_ZP_MAG),
        zp_mag_unit=photcal.get(PHOTCAL_KEY_ZP_MAG_UNIT),
        mag_sys=photcal.get(PHOTCAL_KEY_MAG_SYS),
        effective_wavelength=photcal.get(PHOTCAL_KEY_EFFECTIVE_WAVELENGTH),
        effective_wavelength_unit=photcal.get(
            PHOTCAL_KEY_EFFECTIVE_WAVELENGTH_UNIT
        ),
        free_comments=free_comments,
    )
    period_note, epoch_note = ephemeris_notes(lcd)
    if period is not None and period_note:
        volc.table.meta["period_note"] = period_note
    if epoch is not None and epoch_note:
        volc.table.meta["epoch_note"] = epoch_note
    if epoch is not None and not epoch_is_converted(lcd):
        volc.table.meta["epoch_converted"] = False
    if volc.timesys is not None:
        if envelope.get("refposition"):
            volc.timesys.refposition = str(envelope["refposition"])
        if envelope.get("timescale"):
            volc.timesys.timescale = str(envelope["timescale"]).upper()
        elif meta.get("timescale"):
            volc.timesys.timescale = str(meta["timescale"]).upper()
    return volc


def _ensure_export_provenance(lcd, profile: str | None) -> None:
    """Fills missing provenance from mission metadata or a legacy profile name.

    Args:
        lcd (CurveDash): Lightcurve whose metadata may lack envelope/comments.
        profile (str, optional): Deprecated export profile (``tess``, ``cutout``).
    """
    meta = lcd.metadata if isinstance(getattr(lcd, "metadata", None), dict) else {}
    has_envelope = bool(meta.get(METADATA_KEY_VO_ENVELOPE))
    has_comments = bool(meta.get(METADATA_KEY_FILE_COMMENTS))
    if has_envelope and has_comments:
        return
    mission = str(meta.get("mission") or profile or "").lower()
    if mission == "cutout" or profile == "cutout":
        from skvo_veb.utils.mission_config.tess import attach_cutout_export_provenance

        attach_cutout_export_provenance(lcd)
    elif mission == "tess" or profile == "tess":
        from skvo_veb.utils.mission_config.tess import (
            attach_tess_archive_export_provenance,
        )

        attach_tess_archive_export_provenance(lcd)


def export_curvedash(lcd, table_format: str, profile: str | None = None) -> bytes:
    """Exports a CurveDash instance to the requested file format.

    Assembles one ``VOLightCurve`` from session metadata (photcal + provenance),
    then calls ``write_lightcurve``. There is no VOTable-vs-tabular policy fork
    before that codec step. ``profile`` is deprecated and only back-fills missing
    provenance when callers have not attached it at enrich/build time.

    Args:
        lcd (CurveDash): Application lightcurve state container.
        table_format (str): Target format identifier (e.g. ``'votable_binary'``, ``'ascii.ecsv'``).
        profile (str, optional): Deprecated legacy profile name.

    Returns:
        bytes: Serialised file content.

    Raises:
        PipeException: If the format is unsupported, or the writer refuses the product
            (for example a value without a passband).
    """
    from skvo_veb.utils.curve_dash import CurveDash

    if not isinstance(lcd, CurveDash):
        raise PipeException('export_curvedash expects a CurveDash instance.')

    if table_format not in EXPORT_FORMATS and table_format != "votable":
        raise PipeException(
            f"Unsupported export format '{table_format}'. "
            f"Supported formats: {', '.join(EXPORT_FORMATS)}"
        )

    if profile is not None:
        logger.warning(
            "export_curvedash profile=%r is deprecated; attach provenance on "
            "CurveDash at enrich/build time instead.",
            profile,
        )
    _ensure_export_provenance(lcd, profile)

    try:
        volc = _curvedash_to_export_volc(lcd)
        return write_lightcurve(volc, table_format)
    except (LightcurveIOError, ValueError) as exc:
        # ValueError: the writer refuses what the annotation rules forbid, e.g. a
        # value without a passband; its text says what is missing.
        raise _map_io_error(exc) from exc


def main():
    from skvo_veb.logging_config import configure_logging

    configure_logging()
    # filename = 'data/ASAS19pm/ASas19pm.DAT'
    # lc = vo.VOLightCurve(file_path=filename)
    # print(lc)
    for filename in [
        # 'data/lc_tess_HD182144_TIC_406949643_sector__40_author__SPOC_methods__pdcsap.vot',
        # 'data/OGLE-SMC-CEP-0325-I.vot',
        # 'data/6009363278148078848-G.vot',
        # 'data/AY_Lac-R.vot',
        # 'data/g2_jk.vot',
        # 'data/my_g3.vot',
        'data/ASAS19pm/ASas19pm.dat'
    ]:
        logger.info('Ingesting %s', filename)

        lc1 = ingest_volightcurve_file(filename, Path(filename).name)
        logger.info('%s', lc1)
        json_str = pack_volc_to_json(lc1)
        pretty_print_lc_json(json_str)


if __name__ == "__main__":
    main()
