"""Search orchestration for the Lightcurve Discovery page."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable

from astropy import units as u
from astropy.coordinates import SkyCoord
from astropy.table import Table

from lc_discovery import (
    MissionArchiveMatch,
    archive_id_from_identifiers,
    list_missions,
    resolve_target,
    search,
)
from lc_discovery.catalog_schema import catalog_table_to_row_dicts, read_discovery_truncation_meta
from skvo_veb.utils.coord import parse_coord_to_skycoord, skycoord_to_hms_dms
from skvo_veb.utils.lc_discovery_time_bounds import DiscoveryTimeBounds
from skvo_veb.utils.my_tools import PipeException, safe_float
from skvo_veb.utils.name_resolver import get_name_resolver
from skvo_veb.utils.simbad_resolver import SimbadResolveResult

logger = logging.getLogger(__name__)

SEARCH_MODE_CONE = "cone"
SEARCH_MODE_DIRECT_NAME = "direct_name"
SEARCH_MODE_PROVIDER_RESOLVED_ID = "provider_resolved_id"
SEARCH_MODE_DIRECT_ARCHIVE_ID = "direct_archive_id"
SEARCH_MODE_SIMBAD_ARCHIVE_ID = "simbad_archive_id"
SEARCH_MODE_SIMBAD_CONE = "simbad_cone"
SEARCH_MODE_SIMBAD_MAIN_NAME = "simbad_main_name"


@dataclass(frozen=True)
class SearchOutcome:
    """Result of a Discovery catalogue search."""

    catalog: Table
    resolved_markdown: str
    search_mode: str
    centre_ra_deg: float | None
    centre_dec_deg: float | None
    user_target: str
    archive_match: MissionArchiveMatch | None = None
    simbad_main_id: str | None = None
    time_start_mjd: float | None = None
    time_end_mjd: float | None = None
    radius_value: float | None = None
    radius_unit: str | None = None
    catalog_may_be_truncated: bool = False
    catalog_truncation_detail: str | None = None

    def to_store_dict(self) -> dict:
        """Serialises lightweight metadata for ``dcc.Store``.

        Returns:
            dict: JSON-serialisable search summary without heavy arrays.
        """
        return {
            "search_mode": self.search_mode,
            "centre_ra_deg": self.centre_ra_deg,
            "centre_dec_deg": self.centre_dec_deg,
            "user_target": self.user_target,
            "resolved_markdown": self.resolved_markdown,
            "archive_match": (
                {
                    "archive_id": self.archive_match.archive_id,
                    "match_kind": self.archive_match.match_kind,
                    "matched_label": self.archive_match.matched_label,
                }
                if self.archive_match
                else None
            ),
            "simbad_main_id": self.simbad_main_id,
            "row_count": len(self.catalog),
            "time_start_mjd": self.time_start_mjd,
            "time_end_mjd": self.time_end_mjd,
            "radius_value": self.radius_value,
            "radius_unit": self.radius_unit,
            "catalog_may_be_truncated": self.catalog_may_be_truncated,
            "catalog_truncation_detail": self.catalog_truncation_detail,
        }


def radius_to_arcsec(radius_value: float, radius_unit: str) -> float:
    """Converts a UI radius to arcseconds.

    Args:
        radius_value (float): Numeric radius from the tools panel.
        radius_unit (str): ``arcsec``, ``arcmin``, or ``deg``.

    Returns:
        float: Radius in arcseconds.

    Raises:
        PipeException: When the unit is unsupported or the value is invalid.
    """
    unit = str(radius_unit or "arcsec").strip().lower()
    if radius_value <= 0:
        raise PipeException("Search radius must be positive.")
    if unit == "arcsec":
        return float(radius_value)
    if unit == "arcmin":
        return float(radius_value) * 60.0
    if unit == "deg":
        return float(radius_value) * 3600.0
    raise PipeException(f"Unsupported radius unit '{radius_unit}'.")


def parse_discovery_radius(radius_text: str | None, radius_unit: str) -> float:
    """Parses and validates the radius field from the Discovery UI.

    Args:
        radius_text (str, optional): Radius input value.
        radius_unit (str): Unit selector value.

    Returns:
        float: Radius in arcseconds.

    Raises:
        PipeException: When the radius is missing or invalid.
    """
    radius = safe_float(radius_text)
    if radius is None:
        raise PipeException("Search radius is required.")
    return radius_to_arcsec(float(radius), radius_unit)


def _target_is_coordinates(target: str) -> bool:
    """Checks whether the Target field parses as ICRS coordinates.

    Args:
        target (str): Raw Target input.

    Returns:
        bool: True when ``parse_coord_to_skycoord`` succeeds.
    """
    try:
        parse_coord_to_skycoord(target)
        return True
    except (ValueError, TypeError):
        return False


def _position_markdown_lines(ra_deg: float, dec_deg: float) -> list[str]:
    """Formats coordinate lines for the object card.

    Args:
        ra_deg (float): Right ascension in degrees.
        dec_deg (float): Declination in degrees.

    Returns:
        list[str]: Plain-text coordinate lines.
    """
    coord = SkyCoord(ra=ra_deg * u.deg, dec=dec_deg * u.deg, frame="icrs")
    return [
        skycoord_to_hms_dms(coord),
        f"{ra_deg:.5f}° {dec_deg:.5f}°",
    ]


def _magnitude_label(row) -> str:
    """Builds a LaTeX magnitude label from catalogue filter metadata.

    Args:
        row: Astropy table row with optional ``filter_name`` / ``filter_identifier``.

    Returns:
        str: LaTeX fragment suitable for ``dcc.Markdown`` with ``mathjax=True``.
    """
    filter_name = str(row["filter_name"]) if "filter_name" in row.colnames else ""
    filter_id = str(row["filter_identifier"]) if "filter_identifier" in row.colnames else ""
    normalised = filter_name.strip().upper()
    if normalised in {"G", "GAIA G"} or filter_id.endswith(".G"):
        return r"$G_\mathrm{mag}$"
    if filter_name:
        band = filter_name.split()[-1]
        return rf"${band}_\mathrm{{mag}}$"
    return r"$m_\mathrm{mag}$"


def _simbad_object_markdown(
    simbad_result: SimbadResolveResult, resolver_label: str = "Simbad"
) -> str:
    """Builds unstructured object-property markdown from a name-resolver result.

    Args:
        simbad_result (SimbadResolveResult): Normalised resolver response.
        resolver_label (str): Name of the resolver shown to the user.

    Returns:
        str: Free-form markdown for the resolved-target card.
    """
    lines = [simbad_result.query_name]
    if simbad_result.main_id != simbad_result.query_name:
        lines.append(f"{resolver_label} main identifier: {simbad_result.main_id}")
    lines.extend(_position_markdown_lines(simbad_result.ra_deg, simbad_result.dec_deg))
    if simbad_result.identifiers:
        identifier_lines = "\n".join(
            f"- {identifier}" for identifier in simbad_result.identifiers
        )
        lines.append(f"Identifiers:\n{identifier_lines}")
    return "\n\n".join(lines)


def _catalog_object_markdown(user_target: str, catalog: Table) -> str:
    """Builds object-property markdown from the first catalogue row.

    Args:
        user_target (str): Raw Target input.
        catalog (astropy.table.Table): Catalogue table returned by the provider.

    Returns:
        str: Free-form markdown for the resolved-target card.
    """
    lines = [user_target]
    if len(catalog) == 0:
        return "\n\n".join(lines)

    row = catalog[0]
    object_name = str(row["object_name"])
    if object_name and object_name != user_target:
        lines.append(f"Object name: {object_name}")
    lines.extend(
        _position_markdown_lines(float(row["ra_deg"]), float(row["dec_deg"]))
    )
    if "survey" in catalog.colnames and row["survey"]:
        lines.append(str(row["survey"]))
    if "mag" in catalog.colnames and row["mag"] == row["mag"]:
        lines.append(f"{_magnitude_label(row)}: {float(row['mag']):.3f}")
    return "\n\n".join(lines)


def _coordinate_target_markdown(user_target: str, ra_deg: float, dec_deg: float) -> str:
    """Builds object-card markdown for a coordinate Target field.

    Args:
        user_target (str): Raw Target input (coordinates).
        ra_deg (float): Parsed right ascension in degrees.
        dec_deg (float): Parsed declination in degrees.

    Returns:
        str: Free-form markdown for the resolved-target card.
    """
    lines = [user_target]
    lines.extend(_position_markdown_lines(ra_deg, dec_deg))
    return "\n\n".join(lines)


def _format_discovery_radius(radius_value: float | None, radius_unit: str | None) -> str:
    """Formats the UI search radius for the catalogue table title.

    Args:
        radius_value (float, optional): Numeric radius from the tools panel.
        radius_unit (str, optional): Unit selector value (``arcsec``, ``arcmin``, ``deg``).

    Returns:
        str: Human-readable radius such as ``10 arcsec``, or empty when unknown.
    """
    if radius_value is None or not radius_unit:
        return ""
    unit = str(radius_unit).strip().lower()
    display_value = int(radius_value) if radius_value == int(radius_value) else radius_value
    return f"{display_value} {unit}"


def _publish_discovery_status(
    status_update: Callable[[str], None] | None,
    message: str,
) -> None:
    """Publishes a single-line status message to the Discovery status bar.

    Args:
        status_update (callable, optional): UI callback that replaces the status text.
        message (str): Concise status text for the current search step.
    """
    if status_update is not None:
        status_update(message)


def status_querying_object(provider_name: str, object_label: str) -> str:
    """Builds a status-bar message for a direct object catalogue query.

    Args:
        provider_name (str): Mission provider display name.
        object_label (str): Object name, identifier, or archive id label.

    Returns:
        str: Concise status text.
    """
    return f"Querying {provider_name} for {object_label}…"


def status_querying_cone(
    provider_name: str,
    radius_value: float,
    radius_unit: str,
    *,
    simbad_position: bool = False,
    resolver_label: str = "Simbad",
) -> str:
    """Builds a status-bar message for a cone search.

    Args:
        provider_name (str): Mission provider display name.
        radius_value (float): UI radius value.
        radius_unit (str): UI radius unit.
        simbad_position (bool): When ``True``, the cone centre comes from the name resolver.
        resolver_label (str): Name of the resolver shown to the user.

    Returns:
        str: Concise status text.
    """
    radius_text = _format_discovery_radius(radius_value, radius_unit)
    if simbad_position:
        return (
            f"Querying {provider_name} with a cone search around the {resolver_label} "
            f"position (radius {radius_text})…"
        )
    return f"Querying {provider_name} with a cone search (radius {radius_text})…"


def status_resolving_provider_name(provider_name: str, query_label: str) -> str:
    """Builds a status-bar message for provider-native name resolution.

    Args:
        provider_name (str): Mission provider display name.
        query_label (str): User target or alias being resolved.

    Returns:
        str: Concise status text.
    """
    return f"Resolving {query_label!r} with {provider_name}…"


def status_querying_provider_archive_id(provider_name: str, archive_id: str) -> str:
    """Builds a status-bar message after provider name resolution succeeds.

    Args:
        provider_name (str): Mission provider display name.
        archive_id (str): Mission archive identifier selected by the provider.

    Returns:
        str: Concise status text.
    """
    return f"{provider_name} matched archive id {archive_id}; querying catalogue…"


def status_no_match_asking_simbad(resolver_label: str = "Simbad") -> str:
    """Builds a status-bar message when falling back to name resolution.

    Args:
        resolver_label (str): Name of the resolver shown to the user.

    Returns:
        str: Concise status text.
    """
    return f"No match found. Asking {resolver_label}…"


def status_simbad_resolved(main_id: str, resolver_label: str = "Simbad") -> str:
    """Builds a status-bar message after the name resolver resolves a target.

    Args:
        main_id (str): Main identifier from the resolver.
        resolver_label (str): Name of the resolver shown to the user.

    Returns:
        str: Concise status text.
    """
    return f"Target resolved by {resolver_label} to {main_id}."


def status_querying_archive_id(provider_name: str, archive_id: str) -> str:
    """Builds a status-bar message for an archive-id catalogue query.

    Args:
        provider_name (str): Mission provider display name.
        archive_id (str): Mission archive identifier.

    Returns:
        str: Concise status text.
    """
    return f"Querying {provider_name} for id={archive_id}…"


def catalog_results_header_from_store(search_metadata: dict | None) -> str:
    """Builds the catalogue table title from serialised search metadata.

    Args:
        search_metadata (dict, optional): ``SearchOutcome.to_store_dict()`` payload.

    Returns:
        str: Title text for the results table header, or empty when metadata is missing.
    """
    if not search_metadata:
        return ""
    search_mode = search_metadata.get("search_mode")
    user_target = search_metadata.get("user_target") or ""
    if search_mode in (SEARCH_MODE_CONE, SEARCH_MODE_SIMBAD_CONE):
        lookup = search_metadata.get("simbad_main_id") or user_target
        lookup_prefix = ""
        if search_mode == SEARCH_MODE_SIMBAD_CONE and lookup and str(lookup).strip():
            lookup_prefix = f"{str(lookup).strip()} - "
        centre_ra_deg = search_metadata.get("centre_ra_deg")
        centre_dec_deg = search_metadata.get("centre_dec_deg")
        if centre_ra_deg is not None and centre_dec_deg is not None:
            coord = SkyCoord(
                ra=float(centre_ra_deg) * u.deg,
                dec=float(centre_dec_deg) * u.deg,
                frame="icrs",
            )
            coord_text = skycoord_to_hms_dms(coord)
            radius_text = _format_discovery_radius(
                search_metadata.get("radius_value"),
                search_metadata.get("radius_unit"),
            )
            if radius_text:
                return f"{lookup_prefix}{coord_text}, r = {radius_text}"
            return f"{lookup_prefix}{coord_text}"
    return user_target


def catalog_results_header(outcome: SearchOutcome) -> str:
    """Builds the catalogue table title for the Search results panel.

    Cone searches show the search centre coordinates and radius; name or id
    searches show the target string used for the query.

    Args:
        outcome (SearchOutcome): Completed search result.

    Returns:
        str: Title text for the results table header.
    """
    return catalog_results_header_from_store(outcome.to_store_dict())


def catalog_truncation_notice_from_store(
    search_metadata: dict | None,
) -> tuple[str, dict[str, str]]:
    """Builds the truncation warning from serialised search metadata.

    Args:
        search_metadata (dict, optional): ``SearchOutcome.to_store_dict()`` payload.

    Returns:
        tuple[str, dict]: Notice text and layout style (hidden when not applicable).
    """
    if not search_metadata or not search_metadata.get("catalog_may_be_truncated"):
        return "", {"display": "none"}
    detail = search_metadata.get("catalog_truncation_detail") or (
        "Results may be truncated: the search reached the provider row limit."
    )
    return detail, {"display": "block"}


def catalog_truncation_notice(outcome: SearchOutcome) -> tuple[str, dict[str, str]]:
    """Builds the optional truncation warning under the catalogue results header.

    Args:
        outcome (SearchOutcome): Completed search result.

    Returns:
        tuple[str, dict]: Notice text and layout style (hidden when not applicable).
    """
    return catalog_truncation_notice_from_store(outcome.to_store_dict())


def _mission(mission_id: str):
    """Returns the public mission descriptor for ``mission_id``.

    Args:
        mission_id (str): Registered mission slug.

    Returns:
        Mission descriptor from ``list_missions``.

    Raises:
        PipeException: When the slug is unknown.
    """
    for item in list_missions():
        if item.mission_id == mission_id:
            return item
    raise PipeException(f"Unknown mission '{mission_id}'.")


def _catalog_search(mission_id: str, **kwargs) -> Table:
    """Calls public ``search`` and maps package errors to ``PipeException``.

    Args:
        mission_id (str): Registered mission slug.
        **kwargs: Arguments of ``search``.

    Returns:
        astropy.table.Table: Catalogue rows.

    Raises:
        PipeException: When the mission rejects the query.
    """
    try:
        return search(mission_id, **kwargs)
    except ValueError as exc:
        raise PipeException(str(exc)) from exc


def _provider_time_kwargs(time_bounds: DiscoveryTimeBounds | None) -> dict[str, float | None]:
    """Builds provider ``search_catalog`` time-limit keyword arguments in MJD.

    Args:
        time_bounds (DiscoveryTimeBounds, optional): Parsed UI limits.

    Returns:
        dict: ``time_start_mjd`` and ``time_end_mjd`` for the provider call.
    """
    bounds = time_bounds or DiscoveryTimeBounds()
    return {
        "time_start_mjd": bounds.time_start_mjd,
        "time_end_mjd": bounds.time_end_mjd,
    }


def _ensure_discovery_time_filter_allowed(
    mission,
    time_bounds: DiscoveryTimeBounds | None,
) -> None:
    """Rejects UI time limits when the mission cannot filter discovery results by coverage.

    Args:
        mission: Descriptor from ``list_missions``.
        time_bounds (DiscoveryTimeBounds, optional): Parsed UI limits.

    Raises:
        PipeException: When time bounds are set but the mission does not support them.
    """
    if mission.capabilities.supports_discovery_time_filter:
        return
    bounds = time_bounds or DiscoveryTimeBounds()
    if bounds.time_start_mjd is not None or bounds.time_end_mjd is not None:
        raise PipeException(
            f"{mission.display_name} does not support filtering catalogue results "
            "by time coverage at discovery. Clear the earliest and latest time fields."
        )


def _finish_outcome(
    *,
    user_target: str,
    search_mode: str,
    catalog: Table,
    resolved_markdown: str,
    centre_ra_deg: float | None = None,
    centre_dec_deg: float | None = None,
    archive_match: MissionArchiveMatch | None = None,
    simbad_main_id: str | None = None,
    time_bounds: DiscoveryTimeBounds | None = None,
    radius_value: float | None = None,
    radius_unit: str | None = None,
) -> SearchOutcome:
    """Builds a ``SearchOutcome`` for the UI layer.

    Args:
        user_target (str): Raw Target input.
        search_mode (str): Resolved search strategy identifier.
        catalog (astropy.table.Table): Catalogue table returned by the provider.
        resolved_markdown (str): Object-property markdown for the card.
        centre_ra_deg (float, optional): Centre RA for metadata.
        centre_dec_deg (float, optional): Centre Dec for metadata.
        archive_match (MissionArchiveMatch, optional): Simbad archive id match.
        simbad_main_id (str, optional): Simbad main identifier used on retry.
        time_bounds (DiscoveryTimeBounds, optional): Applied MJD limits.
        radius_value (float, optional): UI radius value for cone-search titles.
        radius_unit (str, optional): UI radius unit for cone-search titles.

    Returns:
        SearchOutcome: Completed search result for the UI layer.
    """
    bounds = time_bounds or DiscoveryTimeBounds()
    may_be_truncated, truncation_detail = read_discovery_truncation_meta(catalog)
    return SearchOutcome(
        catalog=catalog,
        resolved_markdown=resolved_markdown,
        search_mode=search_mode,
        centre_ra_deg=centre_ra_deg,
        centre_dec_deg=centre_dec_deg,
        user_target=user_target,
        archive_match=archive_match,
        simbad_main_id=simbad_main_id,
        time_start_mjd=bounds.time_start_mjd,
        time_end_mjd=bounds.time_end_mjd,
        radius_value=radius_value,
        radius_unit=radius_unit,
        catalog_may_be_truncated=may_be_truncated,
        catalog_truncation_detail=truncation_detail,
    )


def run_catalog_search(
    mission_id: str,
    target: str,
    radius_value: float,
    radius_unit: str,
    *,
    time_bounds: DiscoveryTimeBounds | None = None,
    simbad_resolver: Callable[[str], SimbadResolveResult] | None = None,
    status_update: Callable[[str], None] | None = None,
) -> SearchOutcome:
    """Runs the agreed Discovery search flow for one mission.

    Args:
        mission_id (str): Registered mission slug.
        target (str): Target field text (coordinates or name/id).
        radius_value (float): Numeric radius from the UI field.
        radius_unit (str): Radius unit selector value.
        time_bounds (DiscoveryTimeBounds, optional): Optional MJD limits passed
            to catalogue search.
        simbad_resolver (callable, optional): Injectable Simbad resolver for tests.
        status_update (callable, optional): Replaces the UI status bar text per step.

    Returns:
        SearchOutcome: Catalogue table, markdown summary, and metadata.

    Raises:
        PipeException: When input validation or Simbad resolution fails.
    """
    user_target = str(target or "").strip()
    if not user_target:
        raise PipeException("Please enter a target name or coordinates.")

    mission = _mission(mission_id)
    caps = mission.capabilities
    provider_name = mission.display_name
    radius_arcsec = radius_to_arcsec(radius_value, radius_unit)
    if simbad_resolver is not None:
        resolve_name, resolver_label = simbad_resolver, "Simbad"
    else:
        resolve_name, resolver_label = get_name_resolver()
    time_kwargs = _provider_time_kwargs(time_bounds)
    bounds = time_bounds or DiscoveryTimeBounds()
    radius_display_value = float(radius_value)
    radius_display_unit = str(radius_unit or "arcsec").strip().lower()
    logger.info(
        "Discovery search started mission=%s target=%r radius=%.3f arcsec "
        "time_start_mjd=%s time_end_mjd=%s.",
        mission_id,
        user_target,
        radius_arcsec,
        bounds.time_start_mjd,
        bounds.time_end_mjd,
    )

    if _target_is_coordinates(user_target):
        if not caps.supports_cone_search:
            raise PipeException(
                f"{provider_name} does not support cone search."
            )
        coord = parse_coord_to_skycoord(user_target)
        logger.info(
            "Target %r parsed as coordinates; running provider cone search.",
            user_target,
        )
        _publish_discovery_status(
            status_update,
            status_querying_cone(
                provider_name,
                radius_display_value,
                radius_display_unit,
            ),
        )
        catalog = _catalog_search(
            mission_id,
            ra_deg=float(coord.ra.deg),
            dec_deg=float(coord.dec.deg),
            radius_arcsec=radius_arcsec,
            **time_kwargs,
        )
        ra_deg = float(coord.ra.deg)
        dec_deg = float(coord.dec.deg)
        logger.info(
            "Discovery cone search finished rows=%s centre=(%.5f°, %.5f°).",
            len(catalog),
            ra_deg,
            dec_deg,
        )
        return _finish_outcome(
            user_target=user_target,
            search_mode=SEARCH_MODE_CONE,
            catalog=catalog,
            resolved_markdown=_coordinate_target_markdown(
                user_target, ra_deg, dec_deg
            ),
            centre_ra_deg=ra_deg,
            centre_dec_deg=dec_deg,
            time_bounds=bounds,
            radius_value=radius_display_value,
            radius_unit=radius_display_unit,
        )

    logger.info(
        "Trying direct provider lookup by object name for %r.",
        user_target,
    )
    _publish_discovery_status(
        status_update,
        status_querying_object(provider_name, user_target),
    )
    catalog = _catalog_search(mission_id, object_name=user_target, **time_kwargs)
    if len(catalog) > 0:
        logger.info(
            "Direct provider lookup matched %s row(s) for %r.",
            len(catalog),
            user_target,
        )
        return _finish_outcome(
            user_target=user_target,
            search_mode=SEARCH_MODE_DIRECT_NAME,
            catalog=catalog,
            resolved_markdown=_catalog_object_markdown(user_target, catalog),
            time_bounds=bounds,
        )

    _publish_discovery_status(
        status_update,
        status_resolving_provider_name(provider_name, user_target),
    )
    logger.info(
        "Trying provider-native target resolution for %r.",
        user_target,
    )
    provider_match = resolve_target(mission_id, user_target)
    if provider_match is not None and caps.supports_id_lookup:
        logger.info(
            "Provider resolved %r to archive id %r (%s).",
            user_target,
            provider_match.archive_id,
            provider_match.match_kind,
        )
        _publish_discovery_status(
            status_update,
            status_querying_provider_archive_id(
                provider_name,
                provider_match.archive_id,
            ),
        )
        catalog = _catalog_search(
            mission_id,
            archive_id=provider_match.archive_id,
            **time_kwargs,
        )
        if len(catalog) > 0:
            logger.info(
                "Provider-resolved archive id lookup matched %s row(s) for %r.",
                len(catalog),
                user_target,
            )
            return _finish_outcome(
                user_target=user_target,
                search_mode=SEARCH_MODE_PROVIDER_RESOLVED_ID,
                catalog=catalog,
                resolved_markdown=_catalog_object_markdown(user_target, catalog),
                archive_match=provider_match,
                time_bounds=bounds,
            )
        logger.info(
            "Provider-resolved archive id %r returned no catalogue rows for %r.",
            provider_match.archive_id,
            user_target,
        )
    elif provider_match is not None:
        logger.info(
            "Provider resolved %r to %r but id lookup is unsupported.",
            user_target,
            provider_match.archive_id,
        )
    else:
        logger.info("No provider-native match for %r.", user_target)

    _publish_discovery_status(status_update, status_no_match_asking_simbad(resolver_label))
    logger.info(
        "No direct provider match for %r; resolving via %s.", user_target, resolver_label
    )
    simbad_result = resolve_name(user_target)
    _publish_discovery_status(
        status_update,
        status_simbad_resolved(simbad_result.main_id, resolver_label),
    )
    simbad_markdown = _simbad_object_markdown(simbad_result, resolver_label)
    archive_match = archive_id_from_identifiers(
        mission_id,
        simbad_result.identifiers,
        query_name=simbad_result.query_name,
        main_id=simbad_result.main_id,
        ra_deg=simbad_result.ra_deg,
        dec_deg=simbad_result.dec_deg,
    )
    if archive_match is not None:
        logger.info(
            "Simbad identifiers include mission archive id %r (%s).",
            archive_match.archive_id,
            archive_match.match_kind,
        )
    else:
        logger.info(
            "No %s archive id found in Simbad identifiers for %r.",
            provider_name,
            user_target,
        )
    if archive_match is not None and caps.supports_id_lookup:
        logger.info(
            "Trying direct provider lookup by archive id %r.",
            archive_match.archive_id,
        )
        _publish_discovery_status(
            status_update,
            status_querying_archive_id(provider_name, archive_match.archive_id),
        )
        catalog = _catalog_search(
            mission_id,
            archive_id=archive_match.archive_id,
            **time_kwargs,
        )
        if len(catalog) > 0:
            logger.info(
                "Archive id lookup matched %s row(s) for %r.",
                len(catalog),
                user_target,
            )
            return _finish_outcome(
                user_target=user_target,
                search_mode=SEARCH_MODE_SIMBAD_ARCHIVE_ID,
                catalog=catalog,
                resolved_markdown=simbad_markdown,
                archive_match=archive_match,
                simbad_main_id=simbad_result.main_id,
                time_bounds=bounds,
            )

    if caps.supports_cone_search:
        logger.info(
            "Running provider cone search at Simbad position (%.5f°, %.5f°).",
            simbad_result.ra_deg,
            simbad_result.dec_deg,
        )
        _publish_discovery_status(
            status_update,
            status_querying_cone(
                provider_name,
                radius_display_value,
                radius_display_unit,
                simbad_position=True,
                resolver_label=resolver_label,
            ),
        )
        catalog = _catalog_search(
            mission_id,
            ra_deg=simbad_result.ra_deg,
            dec_deg=simbad_result.dec_deg,
            radius_arcsec=radius_arcsec,
            **time_kwargs,
        )
        logger.info(
            "Simbad cone search finished rows=%s for %r.",
            len(catalog),
            user_target,
        )
        return _finish_outcome(
            user_target=user_target,
            search_mode=SEARCH_MODE_SIMBAD_CONE,
            catalog=catalog,
            resolved_markdown=simbad_markdown,
            centre_ra_deg=simbad_result.ra_deg,
            centre_dec_deg=simbad_result.dec_deg,
            archive_match=archive_match,
            simbad_main_id=simbad_result.main_id,
            time_bounds=bounds,
            radius_value=radius_display_value,
            radius_unit=radius_display_unit,
        )

    logger.info(
        "Retrying provider lookup with Simbad main identifier %r.",
        simbad_result.main_id,
    )
    _publish_discovery_status(
        status_update,
        status_querying_object(provider_name, simbad_result.main_id),
    )
    catalog = _catalog_search(
        mission_id,
        object_name=simbad_result.main_id,
        **time_kwargs,
    )
    logger.info(
        "Simbad main-name lookup finished rows=%s for %r.",
        len(catalog),
        user_target,
    )
    return _finish_outcome(
        user_target=user_target,
        search_mode=SEARCH_MODE_SIMBAD_MAIN_NAME,
        catalog=catalog,
        resolved_markdown=simbad_markdown,
        simbad_main_id=simbad_result.main_id,
        time_bounds=bounds,
    )


def run_catalog_search_for_mission(
    mission_id: str,
    target: str,
    radius_text: str | None,
    radius_unit: str,
    *,
    time_bounds: DiscoveryTimeBounds | None = None,
    simbad_resolver: Callable[[str], SimbadResolveResult] | None = None,
    status_update: Callable[[str], None] | None = None,
) -> SearchOutcome:
    """Convenience wrapper resolving the provider then running the search.

    Args:
        mission_id (str): Registered mission slug from the UI.
        target (str): Target field text.
        radius_text (str, optional): Radius input text.
        radius_unit (str): Radius unit selector value.
        time_bounds (DiscoveryTimeBounds, optional): Optional MJD limits for the
            provider catalogue search.
        simbad_resolver (callable, optional): Injectable Simbad resolver for tests.
        status_update (callable, optional): Replaces the UI status bar text per step.

    Returns:
        SearchOutcome: Completed search result.
    """
    mission = _mission(mission_id)
    _ensure_discovery_time_filter_allowed(mission, time_bounds)
    radius_display_value = safe_float(radius_text)
    if radius_display_value is None:
        raise PipeException("Search radius is required.")
    logger.info(
        "Discovery search for mission=%r target=%r radius=%.3f arcsec.",
        mission_id,
        target,
        radius_to_arcsec(float(radius_display_value), radius_unit),
    )
    return run_catalog_search(
        mission_id,
        target,
        float(radius_display_value),
        radius_unit,
        time_bounds=time_bounds,
        simbad_resolver=simbad_resolver,
        status_update=status_update,
    )


def catalog_rows_for_aggrid(
    catalog: Table,
    *,
    mission_id: str | None = None,
) -> list[dict]:
    """Converts a catalogue table to AgGrid ``rowData``.

    Numeric fields are passed through at full precision; the Discovery AgGrid
    applies per-column ``valueFormatter`` functions for display.

    Args:
        catalog (astropy.table.Table): Validated catalogue table.
        mission_id (str, optional): Mission slug stamped on each row so the
            page can compare without decoding ``lc_key``.

    Returns:
        list[dict]: Rows formatted for the Discovery catalogue AgGrid.
    """
    rows = catalog_table_to_row_dicts(catalog)
    formatted_rows: list[dict] = []
    for row in rows:
        display_row = {
            key: value for key, value in row.items() if key != "#"
        }
        if mission_id:
            display_row["mission_id"] = mission_id
        formatted_rows.append(display_row)
    return formatted_rows
