"""The Sky map window: the declared sky coverage of a mission or service around a position.

Used by the Discovery and the Forced photometry pages. The map is Aladin Lite v2 (the local
copy of ``aladin_lite_react_component``, 0.0.10 or later: one div per map, so a page can hold
two maps). The coverage comes from ``lc_discovery``; the JSON form of each footprint is made
once per server process and shared by all users: it is the same for everyone and holds no
user data.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from functools import lru_cache

import aladin_lite_react_component
import dash_bootstrap_components as dbc
from dash import dcc, html
from lc_discovery.coverage_check import moc_to_json

logger = logging.getLogger(__name__)

SKY_MAP_WIDTH_PX = 760
SKY_MAP_HEIGHT_PX = 520
SKY_MAP_FOV_DEG = 180
GRATICULE_STEP_DEG = 30
MOC_OPACITY = 0.35


def window_ids(prefix: str) -> dict[str, str]:
    """Ids of the parts of one page's window: ``modal``, ``title``, ``choice`` and ``aladin``."""
    return {part: f'{prefix}_skymap_{part}' for part in ('modal', 'title', 'choice', 'aladin')}


def sky_map_window(prefix: str):
    """The window, closed: a title, one choice per mission or service, and the map.

    Args:
        prefix (str): Prefix of the ids, one per page (see ``window_ids``).

    Returns:
        dbc.Modal: The window.
    """
    ids = window_ids(prefix)
    return dbc.Modal(
        [
            dbc.ModalHeader(dbc.ModalTitle(id=ids['title'])),
            dbc.ModalBody(
                [
                    dcc.RadioItems(id=ids['choice'], options=[], inline=True,
                                   labelStyle={'marginRight': '1rem'}),
                    aladin_lite_react_component.AladinLiteReactComponent(
                        id=ids['aladin'],
                        width=SKY_MAP_WIDTH_PX,
                        height=SKY_MAP_HEIGHT_PX,
                        fov=SKY_MAP_FOV_DEG,
                        target='0 0',
                        stars=[],
                        allowFullZoomout=True,
                        graticule=GRATICULE_STEP_DEG,
                        showCooGrid=True,
                    ),
                    html.Div(f'Lines every {GRATICULE_STEP_DEG}°; below a 60° field also the finer '
                             'grid of Aladin.', className='text-muted small'),
                ],
            ),
        ],
        id=ids['modal'],
        is_open=False,
        size='xl',
    )


def choice_options(answers: Iterable[tuple[str, str, str, str]]) -> list[dict]:
    """The choices of the window, each with its coverage dot; the reason on hover.

    Args:
        answers: ``(key, display name, status, reason)`` per mission or service; status is
            ``inside``, ``outside`` or ``unknown`` (``lc_discovery.coverage_check``), or
            ``None`` for a blank dot (no position).

    Returns:
        list[dict]: Options of ``dcc.RadioItems``.
    """
    return [
        {
            'label': html.Span(
                [html.Span(className=f'lc-cov-dot lc-cov-{status}' if status else 'lc-cov-dot'), name],
                title=reason,
            ),
            'value': key,
        }
        for key, name, status, reason in answers
    ]


UNKNOWN_POSITION_TITLE = 'Sky coverage. Position unknown: type coordinates, or Check coverage first.'
UNKNOWN_POSITION_REASON = 'Position unknown.'


def map_view(position: tuple[float, float] | None) -> tuple[str, str, list[dict]]:
    """Title, target and marker of the window.

    The window never resolves a name: without a known position it opens at RA 0, Dec 0
    without a marker.

    Args:
        position (tuple, optional): ICRS RA and Dec, degrees; ``None`` when unknown.

    Returns:
        tuple: The title, the Aladin ``target`` and its ``stars``.
    """
    if position is None:
        return UNKNOWN_POSITION_TITLE, '0 +0', []
    ra_deg, dec_deg = position
    title = f'Sky coverage around {ra_deg:.4f}, {dec_deg:+.4f}'
    star = [{'ra': ra_deg, 'dec': dec_deg, 'name': 'checked position'}]
    return title, f'{ra_deg:.6f} {dec_deg:+.6f}', star


@lru_cache(maxsize=None)
def _moc_json(spatial: str) -> dict:
    """The JSON form of one footprint, made once per server process; callers never change it."""
    return moc_to_json(spatial)


def moc_value(display_name: str, spatial: str | None) -> dict | None:
    """The ``moc`` value of the map for one footprint.

    Args:
        display_name (str): Name of the mission or service, used as the layer name.
        spatial (str, optional): Its declared sky coverage (``MissionCoverage.spatial``).

    Returns:
        dict or None: ``name``, ``json`` and ``opacity``; ``None`` when no sky coverage is declared.
    """
    if spatial is None:
        return None
    return {'name': display_name, 'json': _moc_json(spatial), 'opacity': MOC_OPACITY}
