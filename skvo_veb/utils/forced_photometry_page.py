"""Helpers of the Forced photometry page: the star, the request, the tickets and the results.

All requests and all photometry go through ``lc_discovery.forced_photometry``; this
module only turns its answers into page data and back.

The login of a service is never kept here. It comes from the form with each call,
goes to ``lc_discovery`` as ``credentials`` and is forgotten. ``credentials`` is
always a mapping, so ``lc_discovery`` never falls back to the environment of the
server.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import math
from collections.abc import Mapping, Sequence

import numpy as np
from astropy.io.votable import parse_single_table
from astropy.table import MaskedColumn, Table
from lc_discovery.coverage_check import check_coverage
from lc_discovery.forced_photometry import ForcedLightCurve, ServiceDescriptor, list_services
from lc_discovery.forced_photometry.gaia_position import (
    MAX_RADIUS_ARCSEC,
    candidates_by_position,
    candidates_by_source_id,
    candidates_for_simbad,
    candidates_for_vsx,
    forced_position,
)
from lc_discovery.forced_photometry.ticket import decode_ticket
from lc_discovery.simbad import SimbadResolveResult as DiscoverySimbadResult
from lc_discovery.vsx import VsxNotResolvedError, resolve_vsx

from skvo_veb.utils.coord import parse_coord_to_skycoord
from skvo_veb.utils.lc_discovery_load import (
    fetch_discovery_votable_bytes,
    handover_lc_key,
    store_handover_votable,
)
from skvo_veb.utils.my_tools import PipeException, sanitize_filename
from skvo_veb.utils.sky_map import moc_value
from skvo_veb.utils.simbad_resolver import SimbadUnreachableError, resolve_simbad_name

logger = logging.getLogger(__name__)

SEARCH_POSITION = 'position'
SEARCH_NAME = 'name'
SEARCH_DR3 = 'dr3'
SEARCH_DR4 = 'dr4'

# Circle drawn around the chosen star: light of other stars inside it can be mixed in.
NEIGHBOUR_CIRCLE_ARCSEC = 6.0
PATH_YEARS = (2000, 2010, 2020, 2030)

_CANDIDATE_COLUMNS = (
    'source_id', 'distance_arcsec', 'ra', 'dec', 'ref_epoch', 'pmra', 'pmdec', 'g_mag',
    'fits_hint', 'neighbours', 'brightest_neighbour_g_mag',
)
TICKETS_FILE_KEY = 'forced_photometry_tickets'


def services_by_id() -> dict[str, ServiceDescriptor]:
    """Returns the services of ``lc_discovery`` by their id.

    Returns:
        dict[str, ServiceDescriptor]: Services in the order of ``list_services``.
    """
    return {service.service_id: service for service in list_services()}


# --- finding the star -------------------------------------------------------------------


def _magnitude_range(g_from, g_to) -> tuple[float, float] | None:
    """Reads the G range of the form: both ends or none."""
    if g_from in (None, '') and g_to in (None, ''):
        return None
    if g_from in (None, '') or g_to in (None, ''):
        raise PipeException('Give both ends of the G range, or none.')
    try:
        return float(g_from), float(g_to)
    except (TypeError, ValueError) as exc:
        raise PipeException('The G range must be two numbers, for example 14 and 16.') from exc


def _named_target(name: str, status):
    """Simbad first; VSX only when Simbad does not know the name; stop when Simbad is away.

    Args:
        name (str): Name typed by the user.
        status (Callable[[str], None]): Shows the current step to the user.

    Returns:
        tuple: The Simbad answer (``DiscoverySimbadResult``) or ``None``, the VSX star or
        ``None`` (exactly one of them is given), and the name for the issued files.

    Raises:
        PipeException: When neither knows the name, or Simbad cannot be reached.
    """
    status(f'Asking Simbad for "{name}"…')
    try:
        found = resolve_simbad_name(name)
    except SimbadUnreachableError as exc:
        raise PipeException(
            f'Simbad cannot be reached, so it is unknown whether it knows "{name}". '
            'Try again later, or search by position.'
        ) from exc
    except PipeException:
        found = None
    if found is not None:
        target = DiscoverySimbadResult(
            query_name=found.query_name,
            main_id=found.main_id,
            identifiers=tuple(found.identifiers),
            ra_deg=found.ra_deg,
            dec_deg=found.dec_deg,
        )
        status(f'Simbad: {found.main_id}.')
        return target, None, found.main_id
    status(f'Simbad does not know "{name}". Asking VSX…')
    try:
        star = resolve_vsx(name)
    except VsxNotResolvedError as exc:
        raise PipeException(f'"{name}" is known neither to Simbad nor to VSX.') from exc
    except ValueError as exc:
        raise PipeException(f'Simbad does not know "{name}", and VSX did not answer: {exc}') from exc
    status(f'VSX: {star.name}.')
    return None, star, star.name


def _resolve_name(name: str, radius_arcsec: float, status) -> tuple[Table, str]:
    """Finds the Gaia DR4 candidates of a name (``_named_target``).

    Args:
        name (str): Name typed by the user.
        radius_arcsec (float): Radius for the search around the position.
        status (Callable[[str], None]): Shows the current step to the user.

    Returns:
        tuple: Candidates and the name for the issued files.

    Raises:
        PipeException: When neither knows the name, or Simbad cannot be reached.
    """
    target, star, label = _named_target(name, status)
    status('Asking the Gaia DR4 archive for the star and its neighbours…')
    if target is not None:
        return candidates_for_simbad(target, radius_arcsec), label
    return candidates_for_vsx(star, radius_arcsec), label


def _typed_coordinates(text: str) -> tuple[float, float]:
    """Reads a typed position (ICRS, degrees or hours and degrees).

    Raises:
        PipeException: When the text is not a position.
    """
    try:
        coord = parse_coord_to_skycoord(text)
    except (ValueError, TypeError) as exc:
        raise PipeException(
            'The position is not readable. Examples: "270.89 -30.03" (degrees) '
            'or "18 03 33.6 -30 01 48" (hours, degrees).'
        ) from exc
    return float(coord.ra.deg), float(coord.dec.deg)


def coverage_position(search_by: str, text: str | None, row: Mapping | None) -> tuple[float, float]:
    """The position that Check coverage uses: what is typed in the tools panel.

    A position is read as typed and a name is resolved as by Find stars. A Gaia id needs
    the archive, so for an id the chosen star of the table is used.

    Args:
        search_by (str): ``SEARCH_POSITION``, ``SEARCH_NAME``, ``SEARCH_DR3`` or ``SEARCH_DR4``.
        text (str, optional): The typed position, name or id.
        row (Mapping, optional): The chosen grid row.

    Returns:
        tuple[float, float]: ICRS RA and Dec, degrees.

    Raises:
        PipeException: When nothing is typed, the text is not readable, the name is
            unknown, or (for an id) no star is chosen.
    """
    text = (text or '').strip()
    if search_by in (SEARCH_DR3, SEARCH_DR4):
        if row is None:
            raise PipeException('Find the star first.')
        return float(row['ra']), float(row['dec'])
    if not text:
        raise PipeException('Type a position or a name first.')
    if search_by == SEARCH_POSITION:
        return _typed_coordinates(text)
    if search_by == SEARCH_NAME:
        target, star, _label = _named_target(text, lambda _message: None)
        found = target if target is not None else star
        return float(found.ra_deg), float(found.dec_deg)
    raise PipeException(f'Unknown kind of search: {search_by!r}.')


def known_position(
    search_by: str, text: str | None, row: Mapping | None, known: Sequence[Mapping | None] = ()
) -> tuple[float, float] | None:
    """The position for the Sky map, known without asking the network.

    A position is read as typed; for a Gaia id the chosen star is used. A name is not
    resolved: its position is known only when the same text was resolved before, by Check
    coverage or by Find stars (``known``).

    Args:
        search_by (str): ``SEARCH_POSITION``, ``SEARCH_NAME``, ``SEARCH_DR3`` or ``SEARCH_DR4``.
        text (str, optional): The typed position, name or id.
        row (Mapping, optional): The chosen grid row.
        known (sequence of Mapping): Earlier answers, each with ``search_by``, ``text`` and
            the position as ``ra_deg``/``dec_deg`` or ``centre``.

    Returns:
        tuple or None: ICRS RA and Dec, degrees; ``None`` when unknown.

    Raises:
        PipeException: When a typed position is not readable.
    """
    text = (text or '').strip()
    if search_by in (SEARCH_DR3, SEARCH_DR4):
        return None if row is None else (float(row['ra']), float(row['dec']))
    if not text:
        return None
    if search_by == SEARCH_POSITION:
        return _typed_coordinates(text)
    for item in known:
        if not item or item.get('search_by') != search_by or (item.get('text') or '').strip() != text:
            continue
        if item.get('ra_deg') is not None:
            return float(item['ra_deg']), float(item['dec_deg'])
        if item.get('centre'):
            return float(item['centre'][0]), float(item['centre'][1])
    return None


def find_candidates(search_by: str, text: str, radius_arcsec, g_from=None, g_to=None, status=None) -> dict:
    """Finds the Gaia DR4 candidates for the form of the page.

    Args:
        search_by (str): ``SEARCH_POSITION``, ``SEARCH_NAME``, ``SEARCH_DR3`` or ``SEARCH_DR4``.
        text (str): Position, name or Gaia id.
        radius_arcsec: Radius of the search around a position.
        g_from: Brightest G, for a search by position; empty for none.
        g_to: Faintest G, for a search by position; empty for none.
        status (Callable[[str], None], optional): Shows the current step to the user.

    Returns:
        dict: ``rows`` (``candidate_rows``), ``notes`` (texts of ``lc_discovery``),
        ``object_name`` (empty for a position), ``centre`` (``[ra, dec]`` in degrees,
        or ``None`` when no star was found) and ``radius_arcsec``.

    Raises:
        PipeException: When the input is wrong or an archive does not answer.
    """
    status = status or (lambda _message: None)
    text = str(text or '').strip()
    if not text:
        raise PipeException('Type a position, a name or a Gaia id.')
    try:
        radius = float(radius_arcsec)
    except (TypeError, ValueError) as exc:
        raise PipeException('The radius must be a number of arcseconds.') from exc
    if not 0 < radius <= MAX_RADIUS_ARCSEC:
        raise PipeException(f'The radius must be between 0 and {MAX_RADIUS_ARCSEC:g} arcsec.')
    object_name = ''
    centre = None
    try:
        if search_by == SEARCH_POSITION:
            centre = list(_typed_coordinates(text))
            status(f'Asking the Gaia DR4 archive for the stars within {radius:g}″ and their neighbours…')
            table = candidates_by_position(
                centre[0], centre[1], radius, magnitude_range=_magnitude_range(g_from, g_to)
            )
        elif search_by == SEARCH_NAME:
            table, object_name = _resolve_name(text, radius, status)
        elif search_by in (SEARCH_DR3, SEARCH_DR4):
            if not text.isdigit():
                raise PipeException('A Gaia id has digits only.')
            if search_by == SEARCH_DR3:
                status('Asking the Gaia DR4 archive which DR4 star(s) this DR3 id became, and their neighbours…')
            else:
                status('Asking the Gaia DR4 archive for this star and its neighbours…')
            table = candidates_by_source_id(int(text), release=3 if search_by == SEARCH_DR3 else 4)
        else:
            raise PipeException(f'Unknown kind of search: {search_by!r}.')
    except PipeException:
        raise
    except ValueError as exc:
        raise PipeException(str(exc)) from exc
    rows = candidate_rows(table)
    if rows and centre is None:
        centre = [rows[0]['ra'], rows[0]['dec']]
    return {
        'rows': rows,
        'notes': [str(note) for note in table.meta.get('notes', [])],
        'scope': scope_text(rows, radius),
        'object_name': object_name,
        'centre': centre,
        'search_by': search_by,
        'text': text,
        'radius_arcsec': radius,
    }


def scope_text(rows: Sequence[Mapping], radius_arcsec: float) -> str:
    """Says which stars may be missing from the list, and how to see them.

    A star found by its Gaia id (typed, or given by Simbad or VSX) has no distance from a
    searched position: then the stars around it are not listed. After a search around a
    position, the neighbour counts of ``lc_discovery`` show stars within 6″ of a listed
    star that are not in the list (outside the radius, or removed by the G range).

    Args:
        rows (Sequence[Mapping]): Rows of ``candidate_rows``.
        radius_arcsec (float): Radius of the search.

    Returns:
        str: The explanation, or an empty text when nothing is missing.
    """
    if not rows:
        return ''
    if all(row.get('distance_arcsec') is None for row in rows):
        which = 'this star is' if len(rows) == 1 else 'these stars are'
        return (
            f'Found by its Gaia id, so only {which} listed, not the stars around it. '
            f"To see them, search by position {rows[0]['ra']!r} {rows[0]['dec']!r} "
            '(Gaia DR4, epoch 2017.5), with a G range if you wish.'
        )
    # Each listed star counts the others too, so at most len(rows) - 1 of its neighbours are listed.
    missing = max((row.get('neighbours') or 0) - (len(rows) - 1) for row in rows)
    if missing <= 0:
        return ''
    farthest = max(row['distance_arcsec'] for row in rows if row.get('distance_arcsec') is not None)
    return (
        f'Searched within {radius_arcsec:g}″. At least {missing} more Gaia DR4 star(s) lie within '
        f'{NEIGHBOUR_CIRCLE_ARCSEC:g}″ of a listed star but are not listed (outside the radius, or '
        f'outside the G range). A radius of {math.ceil(farthest + NEIGHBOUR_CIRCLE_ARCSEC):g}″ '
        'without a G range should list them.'
    )


def _plain(value):
    """Turns a table value into JSON: ``None`` for an empty one."""
    if value is None or np.ma.is_masked(value):
        return None
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, (np.integer,)):
        return int(value)
    number = float(value)
    return None if math.isnan(number) else number


def candidate_rows(table: Table) -> list[dict]:
    """Turns the candidate table of ``lc_discovery`` into grid rows.

    ``source_id`` becomes a text: a browser loses digits of a 64-bit number.

    Args:
        table (astropy.table.Table): Candidates from ``gaia_position``.

    Returns:
        list[dict]: One dict per star, in the order of ``lc_discovery``.
    """
    rows = []
    for row in table:
        item = {name: _plain(row[name]) for name in _CANDIDATE_COLUMNS if name in table.colnames}
        item['source_id'] = str(int(row['source_id']))
        rows.append(item)
    return rows


def position_of_row(row: Mapping, object_name: str = ''):
    """Turns a grid row back into the position of a request, through ``forced_position``.

    Args:
        row (Mapping): One row of ``candidate_rows``.
        object_name (str): Name for the issued files; empty when there is none.

    Returns:
        lc_discovery.forced_photometry.ForcedPosition: Position, epoch and motion.
    """
    table = Table()
    table['source_id'] = [int(row['source_id'])]
    for name in ('ra', 'dec', 'ref_epoch', 'pmra', 'pmdec'):
        value = row.get(name)
        table[name] = MaskedColumn([0.0 if value is None else float(value)], mask=[value is None])
    return forced_position(table[0], object_name or f"Gaia DR4 {row['source_id']}")


def coverage_lines(ra_deg: float, dec_deg: float, t0: float | None, t1: float | None) -> list[tuple[str, str, str]]:
    """Compares a position and the time span with the declared coverage of every service.

    A rough look, as on Discovery: only the position is tested against the sky coverage,
    and without a time span only the sky is compared.

    Args:
        ra_deg (float): ICRS right ascension, degrees.
        dec_deg (float): ICRS declination, degrees.
        t0 (float, optional): Start of the time span, MJD.
        t1 (float, optional): End of the time span, MJD.

    Returns:
        list[tuple[str, str, str]]: Display name, status (``inside``, ``outside`` or
        ``unknown``) and reason of each service, in the order of ``list_services``.
    """
    lines = []
    for service in services_by_id().values():
        verdict = check_coverage(service.coverage, ra_deg, dec_deg, t0, t1)
        lines.append((service.display_name, verdict.status, verdict.reason))
    return lines


def sky_map_moc(service_id: str) -> dict | None:
    """The ``moc`` value of the Sky map for one service.

    Args:
        service_id (str): A service of ``list_services``.

    Returns:
        dict or None: ``name``, ``json`` and ``opacity`` for ``AladinLiteReactComponent``;
        ``None`` when the service declares no sky coverage.

    Raises:
        PipeException: When the service is unknown.
    """
    service = services_by_id().get(service_id)
    if service is None:
        raise PipeException(f'Unknown service: {service_id!r}.')
    return moc_value(service.display_name, service.coverage.spatial)


def star_label(row: Mapping, object_name: str = '') -> str:
    """Name of the chosen star for people: the searched name, else its Gaia DR4 id."""
    return object_name or f"Gaia DR4 {row['source_id']}"


def _position_in_year(row: Mapping, year: float) -> list[float]:
    """Position of a star in another year, for the drawing only (a straight line)."""
    years = year - float(row['ref_epoch'])
    dec = float(row['dec'])
    pmra, pmdec = row.get('pmra') or 0.0, row.get('pmdec') or 0.0
    cos_dec = max(math.cos(math.radians(dec)), 1e-6)
    return [
        float(row['ra']) + pmra * years / 3.6e6 / cos_dec,
        dec + pmdec * years / 3.6e6,
    ]


def aladin_stars(rows: Sequence[Mapping]) -> list[dict]:
    """Markers of the candidates for the Aladin component."""
    return [{'name': row['source_id'], 'ra': row['ra'], 'dec': row['dec']} for row in rows]


def aladin_shapes(row: Mapping | None, *, circle: bool, path: bool) -> list[dict]:
    """The neighbour circle and the path 2000-2030 of the chosen star, with a dot every 10 years.

    Args:
        row (Mapping, optional): Chosen grid row.
        circle (bool): Draw the circle.
        path (bool): Draw the path; only for a star with a proper motion.

    Returns:
        list[dict]: Shapes for the ``shapes`` property of Aladin.
    """
    if not row:
        return []
    shapes = []
    if circle:
        shapes.append({
            'type': 'circle', 'ra': row['ra'], 'dec': row['dec'],
            'radius': NEIGHBOUR_CIRCLE_ARCSEC / 3600, 'color': 'white', 'lineWidth': 1,
        })
    if path and row.get('pmra') is not None and row.get('pmdec') is not None:
        points = [_position_in_year(row, year) for year in PATH_YEARS]
        # A dot must stay visible at the scale of the path: 1/80 of its length, at least 0.3″
        length_arcsec = math.hypot(row['pmra'], row['pmdec']) * (PATH_YEARS[-1] - PATH_YEARS[0]) / 1000
        dot_deg = max(0.3, length_arcsec / 80) / 3600
        shapes.append({'type': 'line', 'points': [points[0], points[-1]], 'color': '#00e5ff', 'lineWidth': 2})
        shapes.extend(
            {'type': 'circle', 'ra': ra, 'dec': dec, 'radius': dot_deg, 'color': '#00e5ff', 'lineWidth': 2}
            for ra, dec in points
        )
    return shapes


def search_view(found: Mapping) -> tuple[str | None, float | None]:
    """Centre and field of view of Aladin for a search: the circle, and the paths of the stars.

    Args:
        found (Mapping): Answer of ``find_candidates``.

    Returns:
        tuple: Target ``"ra dec"`` in degrees and the field of view in degrees; ``None`` without a centre.
    """
    centre = found.get('centre')
    if not centre:
        return None, None
    size_arcsec = max(4 * float(found.get('radius_arcsec') or 0), 20.0)
    for row in found.get('rows', []):
        if row.get('pmra') is not None and row.get('pmdec') is not None:
            size_arcsec = max(size_arcsec, 1.5 * math.hypot(row['pmra'], row['pmdec']) * 30 / 1000)
    return f'{centre[0]!r} {centre[1]!r}', size_arcsec / 3600


def motion_text(row: Mapping) -> str:
    """How far the star moves in 10 years, or that Gaia has no motion for it."""
    if row.get('pmra') is None or row.get('pmdec') is None:
        return 'No proper motion in Gaia DR4: the service will measure one fixed position.'
    total = math.hypot(row['pmra'], row['pmdec'])
    return f'Moves {total / 100:.2f}″ in 10 years.'


def neighbour_text(row: Mapping) -> str:
    """Warning about other stars within the neighbour circle, or an empty text."""
    count = row.get('neighbours') or 0
    if not count:
        return ''
    brightest = row.get('brightest_neighbour_g_mag')
    star_g = row.get('g_mag')
    text = f'{count} other Gaia DR4 star(s) within {NEIGHBOUR_CIRCLE_ARCSEC:g}″; their light can be mixed in.'
    if brightest is not None:
        text += f' The brightest has G = {brightest:.2f}'
        text += f' (this star: G = {star_g:.2f}).' if star_g is not None else '.'
    return text


# --- the request ------------------------------------------------------------------------


def read_mjd(value, label: str) -> float | None:
    """Reads one time limit of the form; empty means no limit."""
    if value in (None, ''):
        return None
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise PipeException(f'{label} must be an MJD number, or empty.') from exc


def credentials_from_form(service: ServiceDescriptor, values: Mapping[str, str | None]) -> dict[str, str]:
    """Builds the ``credentials`` of one call from the login fields of the form.

    Always a dict, also an empty one: ``lc_discovery`` then never reads the login of
    the server from its environment.

    Args:
        service (ServiceDescriptor): The service.
        values (Mapping): Field name to the typed value.

    Returns:
        dict[str, str]: Only the fields of this service that are filled in.
    """
    login = {}
    for field in service.credential_fields:
        value = str(values.get(field.name) or '').strip()
        if value:
            login[field.name] = value
    return login


def missing_login(service: ServiceDescriptor, values: Mapping[str, str | None]) -> list[str]:
    """Labels of the login fields of the service that are empty."""
    filled = credentials_from_form(service, values)
    return [field.label for field in service.credential_fields if field.name not in filled]


def request_words(service: ServiceDescriptor, options: Mapping[str, str | None], t0, t1) -> str:
    """Short text of the request for the list: options and time span."""
    words = [str(options[option.name]) for option in service.options if options.get(option.name)]
    if t0 is None and t1 is None:
        words.append('whole history')
    else:
        words.append(f"MJD {'start' if t0 is None else repr(t0)} to {'now' if t1 is None else repr(t1)}")
    return ', '.join(words)


def request_summary(service: ServiceDescriptor | None, row: Mapping | None, options: Mapping, t0, t1) -> str:
    """Text of "What will be sent": exactly the values of the request, no login."""
    if row is None:
        return 'No star chosen yet.'
    if service is None:
        return 'No service chosen yet.'
    position = position_of_row(row)
    motion = (
        'none' if position.pm_ra_masyr is None
        else f'{position.pm_ra_masyr!r}, {position.pm_dec_masyr!r} mas/yr (pm RA with cos Dec)'
    )
    lines = [
        f'to        {service.display_name}',
        f'RA, Dec   {position.ra_deg!r}, {position.dec_deg!r}  (ICRS, degrees)',
        f'epoch     {position.epoch!r}',
        f'motion    {motion}',
    ]
    for option in service.options:
        lines.append(f"{option.name:<9} {options.get(option.name) or 'not chosen'}")
    if t0 is None and t1 is None:
        lines.append('time      whole history')
    else:
        lines.append(f"time      {'start' if t0 is None else f'MJD {t0!r}'} to {'now' if t1 is None else f'MJD {t1!r}'}")
    return '\n'.join(lines)


# --- tickets ----------------------------------------------------------------------------


def ticket_id(ticket: str) -> str:
    """Short id of a ticket for the page: its hash, never the task id itself."""
    return hashlib.sha256(ticket.encode('utf-8')).hexdigest()[:16]


def ticket_entry(ticket: str) -> dict:
    """Entry of "My requests" made from a ticket alone (after submit, or from a file).

    Args:
        ticket (str): Ticket of ``lc_discovery``.

    Returns:
        dict: ``id``, ``ticket``, ``service_id``, ``service``, ``star``, ``request``,
        ``sent_utc``, ``state`` (``not checked``), ``message``, ``results`` and ``notes``.

    Raises:
        PipeException: When the text is not a ticket, or its service is unknown here.
    """
    try:
        contents = decode_ticket(ticket)
    except ValueError as exc:
        raise PipeException(str(exc)) from exc
    service = services_by_id().get(contents.service_id)
    if service is None:
        raise PipeException(f'The service {contents.service_id!r} of this ticket is not available here.')
    request = contents.request
    star = request.position.object_name or (
        f'{request.position.ra_deg:.5f} {request.position.dec_deg:+.5f}'
    )
    return {
        'id': ticket_id(ticket),
        'ticket': ticket,
        'service_id': service.service_id,
        'service': service.display_name,
        'star': star,
        'ra_deg': request.position.ra_deg,
        'dec_deg': request.position.dec_deg,
        'request': request_words(service, request.options, request.time_start_mjd, request.time_end_mjd),
        'sent_utc': contents.submitted_utc.replace('T', ' ')[:16],
        'state': 'not checked',
        'message': '',
        'results': [],
        'notes': [],
    }


def tickets_file(entries: Sequence[Mapping]) -> str:
    """Text of the tickets file: the tickets only, which hold no login."""
    return json.dumps({TICKETS_FILE_KEY: [entry['ticket'] for entry in entries]}, indent=1)


def entries_from_file(content: bytes, known: Sequence[Mapping]) -> tuple[list[dict], list[str]]:
    """Reads a tickets file, without the tickets already in the list.

    Args:
        content (bytes): The file.
        known (Sequence[Mapping]): Current entries.

    Returns:
        tuple: New entries and the problems with the others.

    Raises:
        PipeException: When the file is not a tickets file.
    """
    try:
        tickets = json.loads(content.decode('utf-8'))[TICKETS_FILE_KEY]
    except (UnicodeDecodeError, ValueError, KeyError, TypeError) as exc:
        raise PipeException('This is not a tickets file of this page.') from exc
    if not isinstance(tickets, list):
        raise PipeException('This is not a tickets file of this page.')
    seen = {entry['id'] for entry in known}
    new, problems = [], []
    for number, ticket in enumerate(tickets, start=1):
        try:
            entry = ticket_entry(str(ticket))
        except PipeException as exc:
            problems.append(f'Ticket {number}: {exc}')
            continue
        if entry['id'] not in seen:
            seen.add(entry['id'])
            new.append(entry)
    return new, problems


# --- results ----------------------------------------------------------------------------


def good_points(votable: bytes) -> int | None:
    """Number of points with ``quality_flag`` 0, or ``None`` when the table has no such column."""
    table = parse_single_table(io.BytesIO(votable)).to_table()
    if 'quality_flag' not in table.colnames:
        return None
    return int(np.sum(np.ma.filled(table['quality_flag'], 1) == 0))


def keep_result(entry: Mapping, curve: ForcedLightCurve) -> dict:
    """Keeps one light curve on the server for 24 hours and describes it for the list.

    It is kept as a Discovery handover, so a plain link opens it on Discovery in a new
    browser tab, and the download reads the same copy.

    Args:
        entry (Mapping): Entry of "My requests" the result belongs to.
        curve (ForcedLightCurve): One light curve of the result.

    Returns:
        dict: ``filter``, ``n_points``, ``n_good`` (``None`` when unknown) and ``handover``
        (id for ``/lc_discovery?handover=<id>``).
    """
    handover = store_handover_votable(
        curve.votable,
        {
            'object_name': entry['star'],
            'filter_name': f"{entry['service'].split()[0]} {curve.filter_name}",
            'ra_deg': entry.get('ra_deg'),
            'dec_deg': entry.get('dec_deg'),
        },
    )
    return {
        'filter': curve.filter_name,
        'n_points': curve.n_points,
        'n_good': good_points(curve.votable),
        'handover': handover,
    }


def kept_result(item: Mapping) -> bytes:
    """Returns a light curve kept by ``keep_result``.

    Args:
        item (Mapping): One result of an entry.

    Raises:
        PipeException: When it is no longer on the server.
    """
    lc_key = handover_lc_key(item.get('handover') or '')
    try:
        if lc_key is None:
            raise PipeException('not kept')
        return fetch_discovery_votable_bytes(lc_key)
    except PipeException as exc:
        raise PipeException('This light curve is no longer on the server. Press "Get result" again.') from exc


def result_filename(entry: Mapping, filter_name: str) -> str:
    """File name of one light curve: star, service and filter."""
    return sanitize_filename(f"{entry['star']}_{entry['service_id']}_{filter_name}") + '.vot'
