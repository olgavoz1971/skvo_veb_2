"""Lightcurve Discovery — multi-mission catalogue search and lightcurve workflow.

See ``docs/mission_lightcurve_providers.md`` for architecture.
Styles: ``assets/lc_discovery.css``.
"""

import logging
import uuid

import aladin_lite_react_component
import dash_ag_grid as dag
import dash_bootstrap_components as dbc
import numpy as np
from dash import ALL, Input, Output, State, callback, clientside_callback, ctx, dash, dcc, html, no_update, register_page, set_props
from dash.dependencies import ClientsideFunction
from dash.exceptions import PreventUpdate

from skvo_veb.components.message import status_alert
from skvo_veb.components.loading import SPINNER_STYLE_COMPACT, wrap_with_spinner
from skvo_veb.logging_config import configure_logging
from lc_discovery import list_missions
from lc_discovery.coverage_check import coverage_at
from skvo_veb.utils.curve_dash import CurveDash
from skvo_veb.utils.lc_bridge import (
    build_curvedash_title,
    export_curvedash,
    export_file_extension,
)
from skvo_veb.utils.lc_config import (
    DEFAULT_EPOCH_JD,
    DEFAULT_EXPORT_FORMAT,
    DOMAIN_FLUX,
    DOMAIN_MAG,
    EXPORT_FORMAT_OPTIONS,
    METADATA_KEY_VO_ENVELOPE,
    TIME_AXIS_DATE,
    TIME_AXIS_MJD,
    display_epoch_offset,
)
from skvo_veb.utils.ephemeris_origin import NOTE_FILE, ephemeris_notes, epoch_is_converted
from volightcurve import add_ephemeris_params
from skvo_veb.utils.lc_discovery_aladin import (
    aladin_fov_degrees,
    aladin_marker_name,
    aladin_remount_key,
    aladin_selected_star_from_row,
    aladin_target_from_metadata,
    catalog_rows_to_aladin_stars,
    rows_for_source,
    selection_after_map_click,
)
from skvo_veb.utils.lc_discovery_load import (
    catalog_row_for_lc_key,
    curvedash_with_choice,
    discovery_export_basename,
    fetch_discovery_votable_bytes,
    handover_catalog_row,
    mission_id_from_catalog_row,
)
from skvo_veb.components.column_choice import (
    changed_control,
    column_choice_controls,
    column_choice_ids,
    column_choice_outputs,
    column_choice_payload,
    column_request,
)
from skvo_veb.utils.lc_bridge import calibration_message, column_choice_message
from skvo_veb.utils.lc_config import METADATA_KEY_READINESS
from skvo_veb.utils.lc_readiness import rows_skipped_message
from skvo_veb.utils.lc_discovery_catalog_columns import (
    catalog_column_defs_for_mission,
    empty_discovery_catalog_column_defs,
)
from skvo_veb.utils.lc_discovery_search import (
    catalog_results_header,
    catalog_results_header_from_store,
    catalog_truncation_notice,
    catalog_truncation_notice_from_store,
    catalog_rows_for_aggrid,
    run_catalog_search_for_mission,
)
from skvo_veb.utils.lc_discovery_coverage import coverage_store, known_target_position, target_position
from skvo_veb.utils.sky_map import UNKNOWN_POSITION_REASON, choice_options, map_view, moc_value, sky_map_window
from skvo_veb.utils.lc_discovery_time_bounds import DiscoveryTimeBounds, parse_discovery_time_bounds
from skvo_veb.utils.lc_figure import _uirevision_key, format_timesys_axis_suffix
from skvo_veb.utils.lc_processor.figures import empty_figure, figure_raw_with_trend
from skvo_veb.utils.lc_processor.view import raw_labels, timescale_refposition
from skvo_veb.utils.lc_interaction import (
    apply_zoom_store_to_figure,
    delete_rows_by_perm_indices,
    normalize_selected_perm_store,
)
from skvo_veb.utils.lc_session_cache import (
    generate_user_tab_id,
    has_cached_lc,
    read_serialized_lc,
    write_serialized_lc,
)
from skvo_veb.utils.my_tools import PipeException, float_pattern, positive_float_pattern, safe_float
from skvo_veb.utils.page_session import SESSION_STORE
from skvo_veb.utils.vsx_ephemeris import (
    apply_vsx_ephemeris,
    find_vsx_star,
    forget_vsx_source_if_changed,
    vsx_ephemeris_message,
)

configure_logging()

logger = logging.getLogger(__name__)

register_page(
    __name__,
    name='Lightcurve Discovery',
    order=3,
    path='/lc_discovery',
    title='Lightcurve Discovery',
    in_navbar=True,
)

stack_wrap_style = {'marginBottom': '5px', 'flexWrap': 'wrap'}
mission_label_style = {'display': 'block', 'padding': '2px'}
label_font_size = '1.0em'
switch_label_style_vert = {'display': 'block', 'padding': '2px', 'font-size': label_font_size}
row_class_name = 'd-flex g-2 justify-content-end align-items-end'
group_label_font_size = '1.2em'


LC_DISCOVERY_PAGE_NAMESPACE = 'lc_discovery'
_COLUMN_PREFIX = 'lc-discovery'
_COLUMN_IDS = column_choice_ids(_COLUMN_PREFIX)
DISPLAY_EPOCH_JD = DEFAULT_EPOCH_JD

LC_DISCOVERY_CATALOG_DEFAULT_COL_DEF = {
    'filter': True,
    'floatingFilter': False,
    'sortable': True,
    'suppressHeaderFilterButton': False,
    'suppressHeaderMenuButton': True,
    'resizable': True,
    'wrapText': False,
    'autoHeight': False,
}

LC_DISCOVERY_RADIUS_UNIT_OPTIONS = [
    {'label': 'arcsec', 'value': 'arcsec'},
    {'label': 'arcmin', 'value': 'arcmin'},
    {'label': 'deg', 'value': 'deg'},
]

LC_DISCOVERY_TIME_FORMAT_OPTIONS = [
    {'label': 'MJD', 'value': 'mjd'},
    {'label': 'JD', 'value': 'jd'},
    {'label': 'Date', 'value': 'date'},
]

LC_DISCOVERY_TIME_MIN_PLACEHOLDER_MJD = 'Earliest MJD (optional)'
LC_DISCOVERY_TIME_MAX_PLACEHOLDER_MJD = 'Latest MJD (optional)'

_LC_DISCOVERY_CATALOG_HEADER_DEFAULT = 'Submit a query to list available lightcurves'
_LC_DISCOVERY_SEARCH_STATUS_STYLE_HIDDEN = {'display': 'none'}
_LC_DISCOVERY_SEARCH_STATUS_STYLE_VISIBLE = {'display': 'block'}
# The same size as on the Forced photometry page.
_LC_DISCOVERY_ALADIN_WIDTH = 380
_LC_DISCOVERY_ALADIN_HEIGHT = 380


def _lc_discovery_aladin_placeholder(message: str):
    """Builds the empty-state content shown before catalogue markers exist.

    Args:
        message (str): User-facing placeholder text.

    Returns:
        html.P: Placeholder element for the Aladin container.
    """
    return html.P(message, className='lc-discovery-aladin-empty text-muted mb-0')


def _build_lc_discovery_aladin_view(row_data, search_metadata):
    """Builds a fresh Aladin instance with catalogue markers applied at mount time.

    The bundled ``aladin_lite_react_component`` package only loads ``stars`` during
    its initial script load; updating the prop later is a no-op. Remounting via a
    changing React ``key`` matches the legacy query-by-coordinates page behaviour.

    Args:
        row_data (list[dict]): Current AgGrid catalogue rows.
        search_metadata (dict, optional): Serialised search outcome metadata.

    Returns:
        dash.html components: Aladin view or an empty-state placeholder.
    """
    if not row_data:
        return _lc_discovery_aladin_placeholder(
            'Submit a query to show sources on the sky map.'
        )

    stars = catalog_rows_to_aladin_stars(row_data)
    if not stars:
        return _lc_discovery_aladin_placeholder(
            'No sky coordinates are available for these catalogue rows.'
        )

    return html.Div(
        key=aladin_remount_key(search_metadata, row_data),
        children=[
            aladin_lite_react_component.AladinLiteReactComponent(
                id='lc_discovery_aladin',
                width=_LC_DISCOVERY_ALADIN_WIDTH,
                height=_LC_DISCOVERY_ALADIN_HEIGHT,
                fov=aladin_fov_degrees(search_metadata, row_data),
                target=aladin_target_from_metadata(search_metadata, row_data),
                stars=stars,
            ),
        ],
        className='lc-discovery-aladin-wrap',
    )


def _mission_radio_options(verdicts: dict | None = None):
    """Builds mission radio options from the provider registry, with coverage marks.

    Args:
        verdicts (dict, optional): ``mission_id`` to ``[status, reason]`` from the
            coverage store; without it every mark is blank.

    Returns:
        list[dict]: Dash ``RadioItems`` options for registered missions.
    """
    options = []
    for mission in list_missions():
        status = ((verdicts or {}).get(mission.mission_id) or ('none',))[0]
        options.append({
            'label': html.Span(
                [
                    html.Span(className=f'lc-cov-dot lc-cov-{status}'),
                    mission.display_name,
                    ' ',
                    _plugin_help_button(mission),
                ],
            ),
            'value': mission.mission_id,
        })
    return options


def _plugin_help_button(mission):
    """The ``?`` after a plugin name: its summary on hover, its description on click.

    A click opens ``lc_discovery_plugin_modal`` (callback ``show_plugin_description``) and
    does not select the plugin (``lc_discovery_clientside.js``).

    Args:
        mission: Descriptor from ``list_missions``.

    Returns:
        html.Strong: The button.
    """
    return html.Strong(
        '?',
        id={'type': 'lc-plugin-help', 'mission': mission.mission_id},
        role='button',
        tabIndex=0,
        title=mission.summary,
        className='lc-discovery-help-btn lc-plugin-help',
        **{'aria-label': f'About {mission.display_name}'},
    )


def _plugin_description_body(mission):
    """The summary and the description of a plugin, without the paragraph for agents.

    Args:
        mission: Descriptor from ``list_missions``.

    Returns:
        list: Dash components.
    """
    lines = [
        line for line in mission.description.splitlines()
        if line.strip()
        and not line.startswith('Search row columns:')
        and line.strip() != mission.summary.strip()
    ]
    return [html.P(mission.summary, className='mb-2')] + [
        html.P(line, className='mb-1') for line in lines
    ]


def _coverage_key():
    """The key to the coverage marks, under the plugin list."""
    return html.Div([
        html.Span([html.Span(className=f'lc-cov-dot lc-cov-{status}'), text], className='lc-cov-key')
        for status, text in (('inside', 'may have data'), ('outside', 'no data here'), ('unknown', 'cannot tell'))
    ])


def _default_mission_id():
    """Returns the default selected mission slug for the Search tab.

    Returns:
        str: First registered mission id, or empty string when none are registered.
    """
    missions = list_missions()
    return missions[0].mission_id if missions else ''


def _discovery_catalog_column_defs(mission_id: str | None) -> list[dict]:
    """Builds AgGrid column definitions for the selected discovery mission.

    Args:
        mission_id (str, optional): Registry mission slug from the UI.

    Returns:
        list[dict]: Column definitions aligned with provider catalogue capabilities.
    """
    slug = str(mission_id or '').strip() or _default_mission_id()
    if not slug:
        return empty_discovery_catalog_column_defs()
    return catalog_column_defs_for_mission(slug)


def _mission_id_from_restored_catalog(row_data: list[dict] | None) -> str:
    """Reads the mission slug from the first restored catalogue row.

    Args:
        row_data (list[dict], optional): Serialised AgGrid catalogue rows.

    Returns:
        str: Mission slug stamped on the restored row.

    Raises:
        PipeException: When a restored row is missing a valid ``lc_key``.
    """
    if not row_data:
        raise PipeException('Restored catalogue is empty.')
    mission_id = mission_id_from_catalog_row(row_data[0])
    if not mission_id:
        raise PipeException('Restored catalogue row is missing mission_id.')
    return mission_id


def _click_help(help_id: str, title: str, body, *, placement: str = 'bottom'):
    """Builds a click-triggered ``?`` control and its popover.

    Args:
        help_id (str): Short slug used to build unique component ids.
        title (str): Popover header text.
        body: Popover body as a string or sequence of Dash components.
        placement (str): Bootstrap popover placement.

    Returns:
        tuple: ``(help_button, popover)`` components.
    """
    btn_id = f'lc_discovery_help_{help_id}_btn'
    pop_id = f'lc_discovery_help_{help_id}_popover'
    if not isinstance(body, (list, tuple)):
        body = [html.P(body, className='mb-0')]
    button = html.Strong(
        '?',
        id=btn_id,
        role='button',
        tabIndex=0,
        className='lc-discovery-help-btn',
        **{'aria-label': f'Help: {title}'},
    )
    popover = dbc.Popover(
        [
            dbc.PopoverHeader(title),
            dbc.PopoverBody(body),
        ],
        id=pop_id,
        target=btn_id,
        trigger='legacy',
        placement=placement,
        className='lc-discovery-help-popover',
    )
    return button, popover


def _time_bound_field_row(bound: str):
    """Builds one optional time-bound row (input, format selector, help).

    Args:
        bound (str): ``min`` or ``max`` — selects component ids and help copy.

    Returns:
        tuple: ``(field_row_div, help_popover)`` for the Search tools stack.
    """
    is_min = bound == 'min'
    input_id = f'lc_discovery_time_{bound}_input'
    format_id = f'lc_discovery_time_{bound}_format_select'
    default_placeholder = (
        LC_DISCOVERY_TIME_MIN_PLACEHOLDER_MJD
        if is_min
        else LC_DISCOVERY_TIME_MAX_PLACEHOLDER_MJD
    )
    help_title = 'Earliest time' if is_min else 'Latest time'
    help_body = [
        html.P(
            'Optional limit on the lightcurve epoch span returned by the catalogue '
            'search. Leave this field blank for an open bound.',
            className='mb-2',
        ),
        html.P(
            'Blank earliest time means no lower limit (include all data from the '
            'beginning). Blank latest time means no upper limit (include all data '
            'to the end). You may set either bound alone — for example, only a '
            'latest time returns all lightcurves earlier than that epoch.',
            className='mb-2',
        ),
        html.P(
            'Provider searches always receive these limits in MJD after conversion '
            'from the selected format below.',
            className='mb-2',
        ),
        html.P('Supported formats:', className='mb-1'),
        html.Ul(
            [
                html.Li('MJD — modified Julian date (default), e.g. 57123.45'),
                html.Li('JD — Julian date, e.g. 2457123.45'),
                html.Li('Date — calendar date (UTC), e.g. 2015-06-01'),
            ],
            className='mb-0 ps-3',
        ),
    ]
    help_btn, help_pop = _click_help(f'time_{bound}', help_title, help_body)
    field_row = html.Div(
        [
            dcc.Input(
                id=input_id,
                persistence=True,
                type='search',
                inputMode='numeric',
                placeholder=default_placeholder,
                className='lc-discovery-field-input',
            ),
            dbc.Select(
                id=format_id,
                options=LC_DISCOVERY_TIME_FORMAT_OPTIONS,
                value='mjd',
                persistence=True,
                className='lc-discovery-field-unit',
            ),
            html.Div(help_btn, className='lc-discovery-field-help'),
        ],
        className='lc-discovery-field-row lc-discovery-field-row-time',
    )
    return field_row, help_pop


def _resolved_target_card():
    """Builds the resolved-target summary card (hidden until a search resolves the target).

    Returns:
        dash_bootstrap_components.Card: Card with a Markdown body updated by search callbacks.
    """
    return dbc.Card(
        dbc.CardBody(
            dcc.Markdown(
                '',
                id='lc_discovery_object_card_markdown',
                className='lc-discovery-object-markdown mb-0',
                mathjax=True,
            ),
            className='py-2 px-3',
        ),
        id='lc_discovery_object_card',
        className='lc-discovery-object-card mb-2',
        style={'display': 'none'},
    )


def _search_tools_panel():
    """Builds the Search tab tools column (query + mission selector).

    Returns:
        dash_bootstrap_components.Col: Responsive grey tools panel.
    """
    target_help_btn, target_help_pop = _click_help(
        'target',
        'Target',
        [
            html.P(
                'Enter an object name or sky position in a form understood by '
                'Astropy (and typically Simbad). Examples:',
            ),
            html.Ul(
                [
                    html.Li('Catalogue name: V* DP Peg, TIC 123456789'),
                    html.Li('Sexagesimal: 12 34 56 +07 08 09'),
                    html.Li('Decimal degrees (ICRS): 189.23 -12.45'),
                ],
                className='mb-0 ps-3',
            ),
        ],
    )
    time_min_row, time_min_help = _time_bound_field_row('min')
    time_max_row, time_max_help = _time_bound_field_row('max')
    coverage_help_btn, coverage_help_pop = _click_help(
        'coverage',
        'Coverage marks',
        [
            html.Div(id='lc_discovery_coverage_note', className='mb-1'),
            _coverage_key(),
            html.P(
                'From the coverage each plugin declares, at the position only (not the cone); '
                'no archive is asked. Green does not mean the star is there. The marks are also '
                'refreshed after each query. Sky map draws the sky coverage of a plugin; it marks '
                'typed coordinates, or a name once Check coverage or a query has found it (it '
                'never waits for Simbad).',
                className='mb-0 mt-1',
            ),
        ],
    )
    radius_help_btn, radius_help_pop = _click_help(
        'radius',
        'Search radius',
        [
            html.P(
                'Cone search: catalogue rows within this radius of the search '
                'centre are returned. The centre comes from Target when you enter '
                'sky coordinates (ICRS), or from Simbad when a name resolves to '
                'a position.',
                className='mb-2',
            ),
            html.P(
                'Not used when the provider matches Target directly by object name '
                'or mission archive identifier (for example, a Gaia DR3 source_id). '
                'In those cases the search goes straight to that object.',
                className='mb-0',
            ),
        ],
    )
    return dbc.Col(
        [
            html.Div(
                [
                    html.Div(
                        [
                            dbc.Label(
                                'Target',
                                html_for='lc_discovery_target_input',
                                className='lc-discovery-field-label',
                            ),
                            dcc.Input(
                                id='lc_discovery_target_input',
                                persistence=True,
                                type='search',
                                placeholder='Name or coordinates (ICRS)',
                                className='lc-discovery-field-input lc-discovery-field-input-wide',
                            ),
                            html.Div(target_help_btn, className='lc-discovery-field-help'),
                        ],
                        className='lc-discovery-field-row lc-discovery-field-row-target',
                    ),
                    html.Div(
                        [
                            dcc.Input(
                                id='lc_discovery_radius_input',
                                persistence=True,
                                type='search',
                                inputMode='numeric',
                                value='2',
                                pattern=positive_float_pattern,
                                placeholder='Search radius',
                                className='lc-discovery-field-input',
                            ),
                            dbc.Select(
                                id='lc_discovery_radius_unit_select',
                                options=LC_DISCOVERY_RADIUS_UNIT_OPTIONS,
                                value='arcsec',
                                persistence=True,
                                className='lc-discovery-field-unit',
                            ),
                            html.Div(radius_help_btn, className='lc-discovery-field-help'),
                        ],
                        className='lc-discovery-field-row lc-discovery-field-row-time',
                    ),
                    time_min_row,
                    time_max_row,
                ],
                className='lc-discovery-field-stack',
            ),
            dbc.Stack(
                [
                    dbc.Button(
                        'Submit query',
                        id='lc_discovery_submit_query_button',
                        size='sm',
                        color='primary',
                    ),
                    dbc.Button(
                        'Cancel',
                        id='lc_discovery_cancel_query_button',
                        size='sm',
                        disabled=True,
                    ),
                ],
                direction='horizontal',
                gap=2,
                className='lc-discovery-submit-actions',
            ),
            html.Div(
                '',
                id='lc_discovery_search_status',
                className='lc-discovery-search-status',
                style=_LC_DISCOVERY_SEARCH_STATUS_STYLE_HIDDEN,
            ),
            target_help_pop,
            radius_help_pop,
            dbc.Modal(
                [
                    dbc.ModalHeader(dbc.ModalTitle(id='lc_discovery_plugin_modal_title')),
                    dbc.ModalBody(id='lc_discovery_plugin_modal_body', className='lc-plugin-modal-body'),
                ],
                id='lc_discovery_plugin_modal',
                is_open=False,
                scrollable=True,
                # Looks like the "?" popovers of the page (lc_discovery.css)
                class_name='lc-plugin-modal',
            ),
            sky_map_window('lc_discovery'),
            time_min_help,
            time_max_help,
            _resolved_target_card(),
            html.Hr(className='my-2'),
            html.Details(
                [
                    html.Summary('Data provider'),
                    html.Div(
                        [
                            dbc.Button(
                                'Check coverage',
                                id='lc_discovery_coverage_button',
                                size='sm',
                                color='primary',
                                style={'font-size': label_font_size},
                            ),
                            dbc.Button(
                                'Sky map',
                                id='lc_discovery_skymap_button',
                                size='sm',
                                color='primary',
                                outline=True,
                                style={'font-size': label_font_size},
                            ),
                            html.Span(coverage_help_btn),
                        ],
                        className='lc-cov-row',
                        # Button and "?" on one line, whatever stylesheet the browser holds.
                        style={'display': 'flex', 'alignItems': 'center', 'gap': '0.5rem',
                               'flexWrap': 'nowrap', 'marginTop': '0.375rem'},
                    ),
                    html.Div(id='lc_discovery_coverage_error', className='lc-cov-note text-danger'),
                    html.Div(id='lc_discovery_skymap_alert', className='lc-cov-note text-danger'),
                    coverage_help_pop,
                    dcc.RadioItems(
                        id='lc_discovery_mission_switch',
                        options=_mission_radio_options(),
                        value=_default_mission_id(),
                        persistence=True,
                        labelStyle=mission_label_style,
                        style={'marginTop': '8px'},
                    ),
                    html.P(
                        'Additional missions appear here as providers are registered.',
                        className='text-muted',
                        style={'marginTop': '8px', 'marginBottom': 0},
                    ),
                ],
                open=True,
            ),
        ],

        xs=12,
        # A fixed width (CSS), so the number and unit boxes never overlap.
        class_name='lc-discovery-side',
        style={'padding': '10px', 'background': 'Silver', 'border-radius': '5px'},
        # lg=3,
        # md=4,
        # sm=5,
        # xs=12,
        # style={'padding': '10px', 'background': 'Silver', 'border-radius': '5px'},
    )


def _search_results_panel():
    """Builds the Search tab catalog results column.

    Returns:
        dash_bootstrap_components.Col: Responsive white results panel with AgGrid.
    """
    catalog_help_btn, catalog_help_pop = _click_help(
        'catalog_results',
        'Catalogue results',
        [
            html.P(
                'Each row is one lightcurve product you can load — typically one '
                'object in one filter passband (mission-specific splits apply, '
                'e.g. TESS sectors).',
                className='mb-2',
            ),
            html.P(
                'The layout follows IVOA Simple Spectral Access (SSA) and ObsCore '
                'ideas: one row equals one data product. You do not need to know '
                'those standards to use this page.',
                className='mb-2',
            ),
            html.P(
                'Columns t_min and t_max give the time coverage of each product in '
                'MJD (ObsCore-style names). They may be empty when the archive '
                'does not report a span.',
                className='mb-0',
            ),
        ],
    )
    return dbc.Col(
        [
            html.Div(
                [
                    html.Div(
                        [
                            html.H3(
                                _LC_DISCOVERY_CATALOG_HEADER_DEFAULT,
                                id='lc_discovery_catalog_header',
                                className='fs-6 mb-0 lc-discovery-catalog-title',
                            ),
                            html.Div(
                                catalog_help_btn,
                                className='lc-discovery-field-help',
                            ),
                        ],
                        className='lc-discovery-catalog-header-left',
                    ),
                    html.Div(
                        [
                            wrap_with_spinner(
                                html.Div(
                                    id='lc_discovery_catalog_spinner_target',
                                    className='lc-discovery-catalog-busy',
                                ),
                                size='sm',
                                color='primary',
                                spinner_style=SPINNER_STYLE_COMPACT,
                            ),
                            dbc.Stack(
                                [
                                    dbc.Button(
                                        'Retrieve',
                                        id='lc_discovery_fetch_button',
                                        size='sm',
                                        className='me-2',
                                    ),
                                    dbc.Button(
                                        'ReRetrieve',
                                        id='lc_discovery_refetch_button',
                                        size='sm',
                                        outline=True,
                                        color='warning',
                                        className='me-2',
                                    ),
                                    dbc.Button(
                                        'Cancel',
                                        id='lc_discovery_cancel_fetch_button',
                                        size='sm',
                                        disabled=True,
                                    ),
                                ],
                                direction='horizontal',
                                gap=2,
                            ),
                        ],
                        className='lc-discovery-catalog-header-actions',
                    ),
                ],
                className='lc-discovery-catalog-header-row',
            ),
            html.Div(
                id='lc_discovery_catalog_truncation_notice',
                className='small text-warning mb-2',
                style={'display': 'none'},
            ),
            html.Div(
                [
                    html.Div(
                        [
                            dag.AgGrid(
                                id='lc_discovery_catalog_table',
                                columnDefs=_discovery_catalog_column_defs(
                                    _default_mission_id()
                                ),
                                rowData=[],
                                # Columns stretch to fill the table, as on the Forced photometry page.
                                columnSize='responsiveSizeToFit',
                                defaultColDef=LC_DISCOVERY_CATALOG_DEFAULT_COL_DEF,
                                dashGridOptions={
                                    'theme': 'themeBalham',
                                    # 'rowHeight': 22,
                                    # 'headerHeight': 24,
                                    'rowSelection': {
                                        'mode': 'singleRow',
                                        'checkboxes': False,
                                        'enableClickSelection': True,
                                    },
                                    'animateRows': False,
                                    'pagination': False,
                                    # 'paginationPageSize': 10,
                                    'domLayout': 'normal',
                                    # 'suppressHorizontalScroll': False,
                                    # 'alwaysShowHorizontalScroll': True,
                                    # 'enableCellTextSelection': True,
                                    # "cellSelection": True,
                                    'ensureDomOrder': True,
                                    'getRowId': {
                                        'function': 'params.data.lc_key'
                                    },
                                },
                                className='lc-discovery-catalog-aggrid ag-theme-balham',
                                style={'height': '100%', 'width': '100%'},
                            ),
                        ],
                        id='lc_discovery_catalog_grid_wrap',
                        className='lc-discovery-catalog-grid',
                    ),
                    html.Div(
                        [
                            html.Div(
                                _lc_discovery_aladin_placeholder(
                                    'Submit a query to show sources on the sky map.'
                                ),
                                id='lc_discovery_aladin_container',
                                className='lc-discovery-aladin-wrap',
                            ),
                            html.P(
                                'Click a table row to highlight the object on the map, '
                                'and vice versa.',
                                className='lc-discovery-aladin-hint text-muted mb-0',
                            ),
                        ],
                        className='lc-discovery-aladin-col',
                    ),
                ],
                className='lc-discovery-catalog-body-row',
                # Runtime value from the same constant as the Aladin applet size.
                style={
                    '--lc-discovery-aladin-width': f'{_LC_DISCOVERY_ALADIN_WIDTH}px'
                },
            ),
            html.Div(id='lc_discovery_catalog_alert'),
            catalog_help_pop,
        ],
        xs=12,
        class_name='lc-discovery-main',
    )

def _discovery_empty_figure():
    """Returns the initial empty lightcurve figure (Lightcurve processor style), zoom on.

    Returns:
        plotly.graph_objects.Figure: Empty axes.
    """
    fig = empty_figure(xaxis_title='time', yaxis_title='flux')
    fig.update_layout(dragmode='zoom', clickmode='event+select')
    return fig


def build_discovery_figure(lcd: CurveDash, *, phase_view: bool, time_axis_mode: str):
    """Builds the Discovery plot with the Lightcurve processor figure.

    Same markers, label colours and folded view (phase -0.25 to 1.25) as the
    processor; no trend. The title names the star, band and mission.

    Args:
        lcd (CurveDash): Loaded light curve.
        phase_view (bool): Fold with the current period and epoch.
        time_axis_mode (str): ``mjd`` or ``date``.

    Returns:
        plotly.graph_objects.Figure: The figure; perm indices in ``customdata``.
    """
    invert_y = lcd.active_domain == DOMAIN_MAG
    unit = (lcd.phot_unit or '').strip()
    y_label = 'magnitude' if invert_y else 'flux'
    if unit:
        y_label = f'{y_label}, {unit}'
    timescale, refposition = timescale_refposition(lcd)
    phase = None
    if phase_view:
        phase = np.asarray(lcd.phase, dtype=float)
    fig = figure_raw_with_trend(
        np.asarray(lcd.jd, dtype=float),
        np.asarray(lcd.phot, dtype=float),
        None if lcd.phot_err is None else np.asarray(lcd.phot_err, dtype=float),
        None,
        y_label=y_label,
        invert_y=invert_y,
        show_errors=False,
        uirevision=_uirevision_key(lcd, bool(phase_view), time_axis_mode),
        display_epoch=DISPLAY_EPOCH_JD,
        timescale=timescale,
        refposition=refposition,
        labels=raw_labels(lcd),
        source_index=np.asarray(lcd.perm_index, dtype=int),
        time_axis_mode=time_axis_mode,
        phase=phase,
    )
    fig.update_layout(
        title=dict(text=build_curvedash_title(lcd), font=dict(size=13), x=0.01, y=0.98),
        margin=dict(l=10, r=10, t=36, b=40),
        dragmode='zoom',
    )
    return fig


def _display_epoch_value(lcd: CurveDash) -> float:
    """Returns the epoch input value relative to the display epoch.

    Args:
        lcd (CurveDash): Loaded lightcurve.

    Returns:
        float: Epoch offset for the UI input (``0.0`` when no catalogue epoch).
    """
    return display_epoch_offset(lcd.epoch, DISPLAY_EPOCH_JD)


def _bump_lc_revision() -> str:
    """Returns a new revision token to trigger dependent plot callbacks.

    Returns:
        str: UUID string.
    """
    return str(uuid.uuid4())


def _lightcurve_tools_panel():
    """Builds the Light curve tab tools panel (TESS-style left column, ASAS-SN controls).

    Returns:
        dash_bootstrap_components.Col: Responsive grey tools panel.
    """
    return dbc.Col(
        [
            # dbc.Label(
            #     'Lightcurve tools',
            #     style={'display': 'flex', 'justify-content': 'center'},
            # ),
            html.Div(
                column_choice_controls(
                    _COLUMN_PREFIX,
                    label_class='',
                    label_style={'display': 'block', 'padding': '2px',
                                 'font-size': group_label_font_size},
                ),
                id='lc_discovery_photometry_block',
                className='lc-discovery-photometry-block',
                style={'display': 'none'},
            ),
            dbc.Switch(
                id='lc_discovery_mag_switch',
                label='Magnitude',
                value=False,
                label_style=switch_label_style_vert,
                persistence=False,
                style={'marginBottom': '5px', 'width': '100%'},
            ),
            dcc.RadioItems(
                id='lc_discovery_time_axis_switch',
                options=[
                    {'label': ' MJD', 'value': TIME_AXIS_MJD},
                    {'label': ' Date', 'value': TIME_AXIS_DATE},
                ],
                value=TIME_AXIS_MJD,
                persistence=True,
                labelStyle={
                    'display': 'inline-block',
                    'marginRight': '12px',
                    'font-size': label_font_size,
                },
                inputStyle={'marginRight': '4px'},
                style={'marginBottom': '5px'},
            ),
            dbc.Button(
                'Get ephemeris from VSX',
                id='lc_discovery_vsx_ephemeris_button',
                size='sm',
                title='Ask the AAVSO VSX index for the period and epoch of this star '
                      '(replaces the current values)',
                style={'width': '100%', 'marginBottom': '5px', 'font-size': label_font_size},
            ),
            html.Details(
                [
                    html.Summary('Folding', style={'font-size': group_label_font_size}),
                    dbc.Stack(
                        [
                            dbc.Label(
                                'Period:',
                                html_for='lc_discovery_period_input',
                                style={'width': '7em', 'font-size': label_font_size},
                            ),
                            dcc.Input(
                                id='lc_discovery_period_input',
                                type='search',
                                inputMode='numeric',
                                persistence=False,
                                value=None,
                                pattern=positive_float_pattern,
                                style={'width': '100%'},
                            ),
                        ],
                        direction='horizontal',
                        gap=2,
                        style={'width': '100%', 'min-width': '5ch'},
                    ),
                    dbc.Stack(
                        [
                            dbc.Label(
                                f'Epoch-{DISPLAY_EPOCH_JD}:',
                                html_for='lc_discovery_epoch_input',
                                style={'width': '7em', 'font-size': label_font_size},
                            ),
                            dcc.Input(
                                id='lc_discovery_epoch_input',
                                inputMode='numeric',
                                persistence=False,
                                value=0.0,
                                type='search',
                                pattern=float_pattern,
                                style={'width': '100%'},
                            ),
                        ],
                        direction='horizontal',
                        gap=2,
                        style={'width': '100%', 'min-width': '5ch', 'marginBottom': '5px'},
                    ),
                    dbc.Stack(
                        [
                            dbc.Switch(
                                id='lc_discovery_fold_switch',
                                label='Fold',
                                value=False,
                                label_style=switch_label_style_vert,
                                persistence=False,
                                style={'width': '40%'},
                            ),
                            dbc.Button(
                                'Recalc Phase',
                                id='lc_discovery_recalc_phase_button',
                                size='sm',
                                style={'width': '60%', 'marginBottom': '5px'},
                            ),
                        ],
                        direction='horizontal',
                        gap=2,
                    ),
                ],
                id='lc_discovery_folding_details',
                open=False,
                style={'marginBottom': '1px'},
            ),
            html.Div(
                [
                    dbc.Label(
                        'Unable to fold; the period is unknown',
                        id='lc_discovery_fold_warning_label',
                        style={'display': 'none'},
                    ),
                ],
                id='lc_discovery_fold_controls',
                # style={'min-height': '30px', 'margin-bottom': '0.75rem'},
                style={'margin-bottom': '0.5rem'},

            ),
            html.Div(
                [
                    dbc.Label('Export', 
                                style={'display': 'block', 'padding': '2px', 
                                    'font-size': group_label_font_size}),
                    dbc.Stack(
                        [
                            dbc.Select(
                                options=EXPORT_FORMAT_OPTIONS,
                                value=DEFAULT_EXPORT_FORMAT,
                                id='lc_discovery_export_format_select',
                                style={'width': '50%', 'font-size': label_font_size},
                            ),
                            dbc.Button(
                                'Download',
                                id='lc_discovery_download_button',
                                size='sm',
                                style={'width': '50%', 'font-size': label_font_size},
                            ),
                        ],
                        direction='horizontal',
                        gap=2,
                    ),
                    dbc.Button(
                        'Download entire votable',
                        id='lc_discovery_download_full_button',
                        color='primary',
                        size='sm',
                        # className='w-100',
                        style={'width': '100%', 'font-size': label_font_size},
                        disabled=True,
                    ),
                ],
                className='lc-discovery-export-stack',
            ),
            html.Div(
                wrap_with_spinner(
                    html.Div(
                        id='lc_discovery_photometry_spinner_target',
                        className='lc-discovery-photometry-busy',
                    ),
                    size='sm',
                    color='primary',
                    spinner_style=SPINNER_STYLE_COMPACT,
                ),
                className='lc-discovery-photometry-spinner-row',
            ),
        ],
        xs=12,
        # A fixed width (CSS), so the number and unit boxes never overlap.
        class_name='lc-discovery-side',
        style={'padding': '10px', 'background': 'Silver', 'border-radius': '5px'},
    )


def _lightcurve_graph_panel():
    """Builds the Light curve tab graph and interaction row.

    Returns:
        dash_bootstrap_components.Col: Responsive Plotly graph container.
    """
    return dbc.Col(
        [
            dbc.Row(
                [
                    dcc.Graph(
                        id='lc_discovery_graph',
                        figure=_discovery_empty_figure(),
                        config={
                            'displaylogo': False,
                            'scrollZoom': True,
                            'responsive': True,
                        },
                        className='lc-discovery-graph-wrap',
                        responsive=True,
                        # The height is given here: with responsive=True the Graph's own
                        # style says height 100%, which beats the class, and Plotly then
                        # draws 450 px high whatever the box is.
                        style={'width': '100%', 'height': 'var(--lc-discovery-graph-height)'},
                    ),
                ],
                class_name='g-0',
            ),
            dbc.Row(
                [
                    dcc.Markdown(
                        '_**Click or lasso to mark points. Marks stay until Unselect or Delete selected**_',
                        style={
                            'font-size': 14,
                            'font-family': 'courier',
                            'marginTop': 4,
                            'marginBottom': 10,
                        },
                    ),
                ],
                class_name=row_class_name,
            ),
            dbc.Row(
                [
                    dbc.Col(
                        [
                            dbc.Stack(
                                [
                                    dbc.Button(
                                        'Delete selected',
                                        id='lc_discovery_delete_button',
                                        size='sm',
                                        style={'font-size': label_font_size},
                                    ),
                                    dbc.Button(
                                        'Unselect',
                                        id='lc_discovery_unselect_button',
                                        size='sm',
                                        style={'font-size': label_font_size},
                                    ),
                                ],
                                direction='horizontal',
                                gap=2,
                            ),
                        ],
                        md=6,
                        sm=12,
                    ),
                ],
                class_name=row_class_name,
            ),
            html.Div(
                id='lc_discovery_plot_alert',
                className='lc-discovery-plot-alert',
            ),
        ],
        xs=12,
        class_name='lc-discovery-main',
    )
        # lg=2,
        # md=3,
        # sm=4,
        # xs=12,
        # style={'padding': '10px', 'background': 'Silver', 'border-radius': '5px'},

def layout(handover=None, **_query):
    """Returns the Lightcurve Discovery page layout.

    Args:
        handover (str, optional): Id of a light curve that another page handed over
            (``/lc_discovery?handover=<id>``); it opens on the Lightcurve tab.
        **_query: Other query parameters of the link, ignored.

    Returns:
        dash_bootstrap_components.Container: Full page with Search and Light curve tabs.
    """
    return dbc.Container(
        [
            html.H1(
                'Lightcurve Discovery',
                className='text-primary text-left fs-4 fs-md-3 lc-discovery-page-title',
            ),
            html.P(
                'Cone search across archive missions, then plot and export in one workflow.',
                className='text-muted lc-discovery-intro',
                style={'marginBottom': '12px'},
            ),
            dbc.Tabs(
                [
                    dbc.Tab(
                        label='Search',
                        tab_id='lc_discovery_search_tab',
                        children=[
                            dbc.Row(
                                [_search_tools_panel(), _search_results_panel()],
                                style={'marginBottom': '10px'},
                            ),
                        ],
                    ),
                    dbc.Tab(
                        label='Lightcurve',
                        tab_id='lc_discovery_plot_tab',
                        id='lc_discovery_plot_tab',
                        disabled=True,
                        children=[
                            dbc.Row(
                                [_lightcurve_tools_panel(), _lightcurve_graph_panel()],
                                style={'marginBottom': '10px'},
                            ),
                        ],
                    ),
                ],
                active_tab='lc_discovery_search_tab',
                id='lc_discovery_tabs',
                className='lc-discovery-tabs mb-2',
            ),
            dcc.Store(id='store_lc_discovery_handover', data=handover),
            dcc.Store(id='store_lc_discovery_user_tab_id', **SESSION_STORE),
            dcc.Store(id='store_lc_discovery_lc_revision', **SESSION_STORE),
            dcc.Store(id='store_lc_discovery_catalog', **SESSION_STORE),
            dcc.Store(id='store_lc_discovery_selected_key', **SESSION_STORE),
            dcc.Store(id='store_lc_discovery_focus_source', **SESSION_STORE),
            dcc.Store(id='store_lc_discovery_resolved_target', **SESSION_STORE),
            dcc.Store(id='store_lc_discovery_coverage', **SESSION_STORE),
            dcc.Store(id='store_lc_discovery_photometry_choice', **SESSION_STORE),
            dcc.Store(id='store_lc_discovery_selected_perm', data=[]),
            dcc.Store(id='store_lc_discovery_zoom'),
            dcc.Store(id='store_lc_discovery_clientside'),
            dcc.Download(id='lc_discovery_download'),
            dcc.Download(id='lc_discovery_download_full'),
        ],
        className='g-10 lc-discovery-page',
        fluid=True,
        style={'display': 'flex', 'flexDirection': 'column'},
    )


@callback(
    Output('lc_discovery_catalog_table', 'rowData', allow_duplicate=True),
    Output('lc_discovery_catalog_table', 'columnDefs', allow_duplicate=True),
    Output('lc_discovery_catalog_header', 'children', allow_duplicate=True),
    Output('lc_discovery_catalog_truncation_notice', 'children', allow_duplicate=True),
    Output('lc_discovery_catalog_truncation_notice', 'style', allow_duplicate=True),
    Output('lc_discovery_object_card_markdown', 'children', allow_duplicate=True),
    Output('lc_discovery_object_card', 'style', allow_duplicate=True),
    Output('lc_discovery_search_status', 'children', allow_duplicate=True),
    Output('lc_discovery_search_status', 'style', allow_duplicate=True),
    Output('lc_discovery_catalog_alert', 'children', allow_duplicate=True),
    Output('lc_discovery_catalog_spinner_target', 'children', allow_duplicate=True),
    Output('store_lc_discovery_catalog', 'data', allow_duplicate=True),
    Output('store_lc_discovery_resolved_target', 'data', allow_duplicate=True),
    Input('lc_discovery_submit_query_button', 'n_clicks'),
    State('lc_discovery_mission_switch', 'value'),
    State('lc_discovery_target_input', 'value'),
    State('lc_discovery_radius_input', 'value'),
    State('lc_discovery_radius_unit_select', 'value'),
    State('lc_discovery_time_min_input', 'value'),
    State('lc_discovery_time_min_format_select', 'value'),
    State('lc_discovery_time_max_input', 'value'),
    State('lc_discovery_time_max_format_select', 'value'),
    running=[
        (Output('lc_discovery_submit_query_button', 'disabled'), True, False),
        (Output('lc_discovery_cancel_query_button', 'disabled'), False, True),
    ],
    cancel=[Input('lc_discovery_cancel_query_button', 'n_clicks')],
    progress=[
        Output('lc_discovery_search_status', 'children'),
        Output('lc_discovery_search_status', 'style'),
    ],
    progress_default=(
        '',
        _LC_DISCOVERY_SEARCH_STATUS_STYLE_HIDDEN,
    ),
    background=True,
    prevent_initial_call=True,
)
def submit_catalog_search(
    set_progress,
    n_clicks,
    mission_id,
    target,
    radius_text,
    radius_unit,
    time_min_text,
    time_min_format,
    time_max_text,
    time_max_format,
):
    """Runs the background catalogue search for the selected mission and target.

    Args:
        n_clicks (int): Submit button click count.
        mission_id (str): Selected mission slug.
        target (str): Target field text.
        radius_text (str): Radius input value.
        radius_unit (str): Radius unit selector value.
        time_min_text (str): Earliest-time entry value.
        time_min_format (str): Earliest-time format selector value.
        time_max_text (str): Latest-time entry value.
        time_max_format (str): Latest-time format selector value.

    Returns:
        tuple: AgGrid rows, markdown card, stores, and optional alert components.
    """
    if not n_clicks:
        raise PreventUpdate

    set_props('lc_discovery_object_card', {'style': {'display': 'none'}})
    set_props('lc_discovery_object_card_markdown', {'children': ''})
    set_props('lc_discovery_catalog_alert', {'children': None})
    # Same strip as Retrieve: spinner in the catalogue header (not on the tools log).
    set_props('lc_discovery_catalog_spinner_target', {'children': ''})

    def _update_search_status(message: str) -> None:
        """Replaces the Discovery status bar with the current search step.

        Args:
            message (str): Concise status text for the active step.
        """
        set_progress((message, _LC_DISCOVERY_SEARCH_STATUS_STYLE_VISIBLE))

    logger.info(
        "Discovery Submit clicked mission=%r target=%r radius=%r %r "
        "time_min=%r (%s) time_max=%r (%s).",
        mission_id,
        target,
        radius_text,
        radius_unit,
        time_min_text,
        time_min_format,
        time_max_text,
        time_max_format,
    )
    column_defs = _discovery_catalog_column_defs(mission_id)
    try:
        time_bounds = parse_discovery_time_bounds(
            time_min_text,
            time_min_format,
            time_max_text,
            time_max_format,
        )
        outcome = run_catalog_search_for_mission(
            mission_id,
            target,
            radius_text,
            radius_unit,
            time_bounds=time_bounds,
            status_update=_update_search_status,
        )
    except (PipeException, ValueError) as exc:
        logger.warning("Discovery search failed: %s", exc)
        return (
            [],
            column_defs,
            _LC_DISCOVERY_CATALOG_HEADER_DEFAULT,
            '',
            {'display': 'none'},
            '',
            {'display': 'none'},
            '',
            _LC_DISCOVERY_SEARCH_STATUS_STYLE_HIDDEN,
            status_alert(str(exc), 'warning'),
            None,
            None,
            None,
        )
    except Exception as exc:
        logger.exception("Discovery search failed with an unexpected error.")
        return (
            [],
            column_defs,
            _LC_DISCOVERY_CATALOG_HEADER_DEFAULT,
            '',
            {'display': 'none'},
            '',
            {'display': 'none'},
            '',
            _LC_DISCOVERY_SEARCH_STATUS_STYLE_HIDDEN,
            status_alert(str(exc), 'warning'),
            None,
            None,
            None,
        )

    row_data = catalog_rows_for_aggrid(outcome.catalog, mission_id=mission_id)
    truncation_text, truncation_style = catalog_truncation_notice(outcome)
    logger.info(
        "Discovery search mission=%s mode=%s rows=%s",
        mission_id,
        outcome.search_mode,
        len(row_data),
    )
    return (
        row_data,
        column_defs,
        catalog_results_header(outcome),
        truncation_text,
        truncation_style,
        outcome.resolved_markdown,
        {'display': 'block'},
        '',
        _LC_DISCOVERY_SEARCH_STATUS_STYLE_HIDDEN,
        None,
        None,
        row_data,
        outcome.to_store_dict(),
    )


@callback(
    Output('lc_discovery_aladin_container', 'children'),
    Output('store_lc_discovery_selected_key', 'data', allow_duplicate=True),
    Output('store_lc_discovery_focus_source', 'data', allow_duplicate=True),
    Output('lc_discovery_catalog_table', 'selectedRows', allow_duplicate=True),
    Input('store_lc_discovery_resolved_target', 'data'),
    Input('store_lc_discovery_catalog', 'data'),
    prevent_initial_call='initial_duplicate',
)
def refresh_lc_discovery_aladin(search_metadata, catalog_store):
    """Rebuilds Aladin from session search stores, not from AgGrid row selection.

    Uses the catalogue Store so in-tab remount can remount the map before the
    grid finishes rehydrating. Does not depend on ``lc_discovery_aladin`` being
    present in the layout already.

    Args:
        search_metadata (dict, optional): Serialised search outcome metadata.
        catalog_store (list[dict], optional): Serialised catalogue row dicts.

    Returns:
        tuple: Fresh Aladin view (or placeholder), then cleared product key,
        focus source, and table selection.

    Raises:
        PreventUpdate: When neither store has content to show.
    """
    rows = catalog_store or []
    if not search_metadata and not rows:
        raise PreventUpdate
    if ctx.triggered_id not in (
        'store_lc_discovery_resolved_target',
        'store_lc_discovery_catalog',
    ):
        raise PreventUpdate
    return _build_lc_discovery_aladin_view(rows, search_metadata), None, None, []


@callback(
    Output('store_lc_discovery_selected_key', 'data', allow_duplicate=True),
    Output('store_lc_discovery_focus_source', 'data', allow_duplicate=True),
    Input('lc_discovery_catalog_table', 'selectedRows'),
    State('store_lc_discovery_focus_source', 'data'),
    prevent_initial_call=True,
)
def update_lc_discovery_selection_state(selected_rows, current_focus_source):
    """Derives the Retrieve product and focused source from the table selection.

    The selected row (``lc_key``) is the only product identity. Selecting a row
    also focuses its source (``object_name``). An empty selection clears the
    product but leaves the focused source, so a map click that clears the
    selection keeps its focus.

    Args:
        selected_rows (list[dict], optional): AgGrid selected rows.
        current_focus_source (str, optional): Current focused source.

    Returns:
        tuple: Selected ``lc_key`` (or ``None``) and the focus source
        (or ``no_update``).
    """
    if not selected_rows:
        return None, no_update
    row = selected_rows[0]
    source = aladin_marker_name(row)
    return row.get('lc_key'), (no_update if source == current_focus_source else source)


@callback(
    Output('store_lc_discovery_focus_source', 'data', allow_duplicate=True),
    Output('lc_discovery_catalog_table', 'selectedRows', allow_duplicate=True),
    Output('lc_discovery_catalog_table', 'scrollTo', allow_duplicate=True),
    Input('lc_discovery_aladin', 'selectedStar'),
    State('lc_discovery_catalog_table', 'rowData'),
    State('lc_discovery_catalog_table', 'selectedRows'),
    State('store_lc_discovery_focus_source', 'data'),
    prevent_initial_call=True,
)
def update_lc_discovery_focus_from_aladin(
    selected_star,
    row_data,
    selected_rows,
    current_focus_source,
):
    """Focuses a source after a map marker click and adjusts the table selection.

    Keeps a selected row of the same source; otherwise selects the first row of
    the source and scrolls to it by row id.

    Args:
        selected_star (dict, optional): Aladin ``selectedStar`` payload.
        row_data (list[dict]): Current AgGrid catalogue rows.
        selected_rows (list[dict], optional): Current table selection.
        current_focus_source (str, optional): Current focused source.

    Returns:
        tuple: Focus source, new ``selectedRows`` (or ``no_update``), and
        ``scrollTo`` for the first row of the source.

    Raises:
        PreventUpdate: When the click does not resolve to a catalogue source.
    """
    if not selected_star or not selected_star.get('name') or not row_data:
        raise PreventUpdate
    source = str(selected_star['name'])
    if not rows_for_source(row_data, source):
        raise PreventUpdate
    new_selection = selection_after_map_click(row_data, source, selected_rows)
    if new_selection is None and source == current_focus_source:
        raise PreventUpdate
    shown_row = selected_rows[0] if new_selection is None else new_selection[0]
    return (
        no_update if source == current_focus_source else source,
        no_update if new_selection is None else new_selection,
        {'rowId': shown_row['lc_key']},
    )


@callback(
    Output('lc_discovery_aladin', 'selectedStar', allow_duplicate=True),
    Input('store_lc_discovery_focus_source', 'data'),
    State('lc_discovery_catalog_table', 'rowData'),
    State('lc_discovery_aladin', 'selectedStar'),
    prevent_initial_call=True,
)
def sync_lc_discovery_focus_to_aladin(source, row_data, current_star):
    """Selects the Aladin marker of the focused source.

    Registered against a dynamic id (``suppress_callback_exceptions``); it only
    runs once Aladin is mounted.

    Args:
        source (str, optional): Focused source (``object_name``).
        row_data (list[dict]): Current AgGrid catalogue rows.
        current_star (dict, optional): Current Aladin ``selectedStar`` payload.

    Returns:
        dict: Updated Aladin ``selectedStar`` payload.

    Raises:
        PreventUpdate: When the map already shows the source or it is unknown.
    """
    if not source or not row_data:
        raise PreventUpdate
    if current_star and current_star.get('name') == source:
        raise PreventUpdate
    source_rows = rows_for_source(row_data, source)
    if not source_rows:
        raise PreventUpdate
    return aladin_selected_star_from_row(source_rows[0])


clientside_callback(
    ClientsideFunction(
        namespace='clientside',
        function_name='lcDiscoveryMinTimePlaceholder',
    ),
    Output('lc_discovery_time_min_input', 'placeholder'),
    Input('lc_discovery_time_min_format_select', 'value'),
)

clientside_callback(
    ClientsideFunction(
        namespace='clientside',
        function_name='lcDiscoveryMaxTimePlaceholder',
    ),
    Output('lc_discovery_time_max_input', 'placeholder'),
    Input('lc_discovery_time_max_format_select', 'value'),
)

@callback(
    output=dict(
        table_data=Output('lc_discovery_catalog_table', 'rowData', allow_duplicate=True),
        column_defs=Output('lc_discovery_catalog_table', 'columnDefs', allow_duplicate=True),
        table_header=Output('lc_discovery_catalog_header', 'children', allow_duplicate=True),
        truncation_text=Output('lc_discovery_catalog_truncation_notice', 'children', allow_duplicate=True),
        truncation_style=Output('lc_discovery_catalog_truncation_notice', 'style', allow_duplicate=True),
        object_card_markdown=Output('lc_discovery_object_card_markdown', 'children', allow_duplicate=True),
        object_card_style=Output('lc_discovery_object_card', 'style', allow_duplicate=True),
    ),
    inputs=dict(
        catalog_store=Input('store_lc_discovery_catalog', 'data'),
    ),
    state=dict(
        search_metadata=State('store_lc_discovery_resolved_target', 'data'),
        current_rows=State('lc_discovery_catalog_table', 'rowData'),
    ),
    prevent_initial_call='initial_duplicate',
)
def restore_lc_discovery_search_table(catalog_store, search_metadata, current_rows):
    """Rebuilds Search-tab chrome from session stores after in-tab navigation.

    Catalogue rows stay in ``store_lc_discovery_catalog``; this callback writes
    them back to AgGrid on remount. Aladin is remounted separately by
    ``refresh_lc_discovery_aladin`` from the same stores. Photometry is not
    involved.

    Args:
        catalog_store (list[dict], optional): Serialised catalogue row dicts.
        search_metadata (dict, optional): Serialised search outcome metadata.
        current_rows (list[dict], optional): Current AgGrid catalogue rows.

    Returns:
        dict: Restored grid, header, and object card.

    Raises:
        PreventUpdate: When the catalogue store is empty or the grid already
            has rows (Submit already populated it).
    """
    if ctx.triggered_id != 'store_lc_discovery_catalog':
        raise PreventUpdate
    rows = catalog_store or []
    if not rows:
        raise PreventUpdate
    if current_rows:
        raise PreventUpdate
    truncation_text, truncation_style = catalog_truncation_notice_from_store(
        search_metadata
    )
    markdown = ''
    if isinstance(search_metadata, dict):
        markdown = search_metadata.get('resolved_markdown') or ''
    header = catalog_results_header_from_store(search_metadata)
    logger.info(
        'Discovery restored catalogue chrome rows=%s',
        len(rows),
    )
    return {
        'table_data': rows,
        'column_defs': _discovery_catalog_column_defs(
            _mission_id_from_restored_catalog(rows)
        ),
        'table_header': header or no_update,
        'truncation_text': truncation_text,
        'truncation_style': truncation_style,
        'object_card_markdown': markdown,
        'object_card_style': {'display': 'block'} if markdown else {'display': 'none'},
    }


@callback(
    Output('lc_discovery_plot_tab', 'disabled', allow_duplicate=True),
    Output('lc_discovery_tabs', 'active_tab', allow_duplicate=True),
    Input('store_lc_discovery_user_tab_id', 'data'),
    prevent_initial_call='initial_duplicate',
)
def restore_lc_discovery_tabs(user_tab_id):
    """Re-opens the Light curve tab when this tab still has a cached working curve.

    Args:
        user_tab_id (str, optional): Browser tab id from session storage.

    Returns:
        tuple: Plot tab enabled and selected.

    Raises:
        PreventUpdate: When there is no tab id or no cached lightcurve.
    """
    if not user_tab_id:
        raise PreventUpdate
    if not has_cached_lc(LC_DISCOVERY_PAGE_NAMESPACE, user_tab_id):
        raise PreventUpdate
    logger.info('Discovery restored Lightcurve tab from session cache.')
    return False, 'lc_discovery_plot_tab'


@callback(
    Output('lc_discovery_period_input', 'value', allow_duplicate=True),
    Output('lc_discovery_epoch_input', 'value', allow_duplicate=True),
    Output('lc_discovery_mag_switch', 'value', allow_duplicate=True),
    Output('lc_discovery_fold_switch', 'value', allow_duplicate=True),
    Input('store_lc_discovery_user_tab_id', 'data'),
    prevent_initial_call='initial_duplicate',
)
def restore_lc_discovery_curve_controls(user_tab_id):
    """Refills Light curve tools from the session-cached ``CurveDash``.

    Period, epoch, magnitude domain, and fold flag are scientific state on the
    cached curve (updated when the user folds or toggles magnitude). Remount
    must not leave those inputs empty while the plot restores from disk.

    Args:
        user_tab_id (str, optional): Browser tab id from session storage.

    Returns:
        tuple: Period, display epoch, magnitude switch, fold switch.

    Raises:
        PreventUpdate: When there is no tab id or no cached lightcurve.
    """
    if not user_tab_id:
        raise PreventUpdate
    if not has_cached_lc(LC_DISCOVERY_PAGE_NAMESPACE, user_tab_id):
        raise PreventUpdate
    try:
        lcd = CurveDash.from_serialized(
            read_serialized_lc(LC_DISCOVERY_PAGE_NAMESPACE, user_tab_id)
        )
    except Exception as exc:
        logger.warning('Discovery restore curve controls failed: %s', exc)
        raise PreventUpdate from exc
    # Full precision: Recalc Phase writes the box value back onto the curve.
    period = lcd.period or None
    logger.info('Discovery restored curve controls from session cache.')
    return (
        period,
        _display_epoch_value(lcd),
        lcd.active_domain == DOMAIN_MAG,
        bool(lcd.folded_view),
    )


@callback(
    Output('lc_discovery_plot_tab', 'disabled'),
    Input('lc_discovery_catalog_table', 'rowData'),
    Input('store_lc_discovery_user_tab_id', 'data'),
)
def toggle_lc_discovery_plot_tab(row_data, user_tab_id):
    """Enables the Light curve tab when a catalogue or a cached curve exists.

    A cache hit is enough after layout remount: the working curve lives on
    disk, not in AgGrid ``rowData``.

    Args:
        row_data (list[dict]): Current AgGrid catalogue rows.
        user_tab_id (str, optional): Session cache key.

    Returns:
        bool: ``True`` to keep the tab disabled.
    """
    if row_data:
        return False
    if user_tab_id and has_cached_lc(LC_DISCOVERY_PAGE_NAMESPACE, user_tab_id):
        return False
    return True


@callback(
    Output('lc_discovery_fetch_button', 'disabled'),
    Output('lc_discovery_refetch_button', 'disabled'),
    Input('store_lc_discovery_selected_key', 'data'),
)
def toggle_lc_discovery_fetch_buttons(lc_key):
    """Enables catalogue fetch buttons when a row is highlighted.

    Args:
        lc_key (str, optional): Serialised fetch handle for the selected row.

    Returns:
        tuple: ``(retrieve_disabled, reretrieve_disabled)`` flags.
    """
    disabled = not lc_key
    return disabled, disabled


def _load_curve_outputs(catalog_row, lc_key, *, force_refresh, phase_view, user_tab_id):
    """Loads one light curve into this tab and returns the outputs that show it.

    Shared by a fetch from the catalogue and a light curve handed over by another page.

    Args:
        catalog_row (dict): Catalogue row with ``lc_key``.
        lc_key (str): Its ``lc_key``.
        force_refresh (bool): Bypass the caches.
        phase_view (bool): Current fold switch state.
        user_tab_id (str, optional): Session plot-store key; a new one when missing.

    Returns:
        dict: The outputs of ``fetch_lc_discovery_lightcurve``.

    Raises:
        PipeException: When the light curve cannot be read.
    """
    fold_controls_style = {'display': 'block', 'min-height': '30px'}
    fold_warning_style = {'display': 'none'}
    lcd, choice = curvedash_with_choice(
        catalog_row,
        force_refresh=force_refresh,
    )
    photometry_choice = {
        'lc_key': lc_key,
        'catalog_row': catalog_row,
        'choice': column_choice_payload(choice),
    }
    lcd.folded_view = bool(phase_view)

    # Full precision: Recalc Phase writes the box value back onto the curve.
    period = lcd.period or None
    if period is None:
        fold_controls_style = {'display': 'none', 'min-height': '30px'}
        fold_warning_style = {'display': 'block'}
        lcd.folded_view = False

    if user_tab_id is None:
        user_tab_id = generate_user_tab_id()

    write_serialized_lc(LC_DISCOVERY_PAGE_NAMESPACE, user_tab_id, lcd.serialize())
    set_props(_COLUMN_IDS['calibration'], {'children': calibration_message(lcd.metadata)})
    return dict(
        plot_alert_message=_column_choice_alert(lcd, choice),
        fold_controls_style=fold_controls_style,
        fold_warning_style=fold_warning_style,
        user_tab_id=user_tab_id,
        revision=_bump_lc_revision(),
        period_val=period,
        epoch_val=_display_epoch_value(lcd),
        mag_switch=lcd.active_domain == DOMAIN_MAG,
        fold_switch=lcd.folded_view,
        fetch_spinner=None,
        catalog_alert_message=None,
        plot_tab_disabled=False,
        active_tab='lc_discovery_plot_tab',
        selected_perm=[],
        zoom=None,
        photometry_choice=photometry_choice,
    )


@callback(
    output=dict(
        plot_alert_message=Output('lc_discovery_plot_alert', 'children', allow_duplicate=True),
        fold_controls_style=Output('lc_discovery_fold_controls', 'style', allow_duplicate=True),
        fold_warning_style=Output('lc_discovery_fold_warning_label', 'style', allow_duplicate=True),
        user_tab_id=Output('store_lc_discovery_user_tab_id', 'data', allow_duplicate=True),
        revision=Output('store_lc_discovery_lc_revision', 'data', allow_duplicate=True),
        period_val=Output('lc_discovery_period_input', 'value', allow_duplicate=True),
        epoch_val=Output('lc_discovery_epoch_input', 'value', allow_duplicate=True),
        mag_switch=Output('lc_discovery_mag_switch', 'value', allow_duplicate=True),
        fold_switch=Output('lc_discovery_fold_switch', 'value', allow_duplicate=True),
        fetch_spinner=Output('lc_discovery_catalog_spinner_target', 'children', allow_duplicate=True),
        catalog_alert_message=Output('lc_discovery_catalog_alert', 'children', allow_duplicate=True),
        plot_tab_disabled=Output('lc_discovery_plot_tab', 'disabled', allow_duplicate=True),
        active_tab=Output('lc_discovery_tabs', 'active_tab', allow_duplicate=True),
        selected_perm=Output('store_lc_discovery_selected_perm', 'data', allow_duplicate=True),
        zoom=Output('store_lc_discovery_zoom', 'data', allow_duplicate=True),
        photometry_choice=Output('store_lc_discovery_photometry_choice', 'data', allow_duplicate=True),
    ),
    inputs=dict(
        download_clicks=Input('lc_discovery_fetch_button', 'n_clicks'),
        redownload_clicks=Input('lc_discovery_refetch_button', 'n_clicks'),
    ),
    state=dict(
        mission_id=State('lc_discovery_mission_switch', 'value'),
        lc_key=State('store_lc_discovery_selected_key', 'data'),
        row_data=State('lc_discovery_catalog_table', 'rowData'),
        phase_view=State('lc_discovery_fold_switch', 'value'),
        user_tab_id=State('store_lc_discovery_user_tab_id', 'data'),
    ),
    running=[
        (Output('lc_discovery_fetch_button', 'disabled'), True, False),
        (Output('lc_discovery_refetch_button', 'disabled'), True, False),
        (Output('lc_discovery_cancel_fetch_button', 'disabled'), False, True),
    ],
    cancel=[Input('lc_discovery_cancel_fetch_button', 'n_clicks')],
    background=True,
    prevent_initial_call=True,
)
def fetch_lc_discovery_lightcurve(
    download_clicks,
    redownload_clicks,
    mission_id,
    lc_key,
    row_data,
    phase_view,
    user_tab_id,
):
    """Fetches the highlighted catalogue row via the public ``fetch`` API.

    ``curvedash_with_choice`` calls ``lc_discovery.fetch`` and converts
    VOTable bytes through ``VOLightCurve``. The resulting ``CurveDash`` is held
    in the per-session plot store for interactive tools. The choosable
    photometry columns go to ``store_lc_discovery_photometry_choice``.

    Args:
        download_clicks (int): Retrieve button click count.
        redownload_clicks (int): Reretrieve button click count.
        mission_id (str): Selected mission slug from the UI.
        lc_key (str): Serialised fetch handle for the selected row.
        row_data (list[dict]): Current AgGrid catalogue rows.
        phase_view (bool): Current fold switch state.
        user_tab_id (str, optional): Session plot-store key.

    Returns:
        dict: Updated stores, fold controls, tab state, and status messages.
    """
    if not ctx.triggered_id or not lc_key:
        raise PreventUpdate

    set_props('lc_discovery_catalog_spinner_target', {'children': ''})
    set_props('lc_discovery_catalog_alert', {'children': None})

    force_refresh = ctx.triggered_id == 'lc_discovery_refetch_button'
    catalog_row = catalog_row_for_lc_key(row_data, lc_key)
    if catalog_row is None:
        return dict(
            plot_alert_message=None,
            fold_controls_style={'display': 'none', 'min-height': '30px'},
            fold_warning_style={'display': 'none'},
            user_tab_id=no_update,
            revision=no_update,
            period_val=no_update,
            epoch_val=no_update,
            mag_switch=no_update,
            fold_switch=no_update,
            fetch_spinner=None,
            catalog_alert_message=status_alert(
                'Selected row is no longer in the catalogue table.',
                'warning',
            ),
            plot_tab_disabled=no_update,
            active_tab=no_update,
            selected_perm=no_update,
            zoom=no_update,
            photometry_choice=no_update,
        )

    if mission_id and mission_id_from_catalog_row(catalog_row) != mission_id:
        return dict(
            plot_alert_message=None,
            fold_controls_style={'display': 'none', 'min-height': '30px'},
            fold_warning_style={'display': 'none'},
            user_tab_id=no_update,
            revision=no_update,
            period_val=no_update,
            epoch_val=no_update,
            mag_switch=no_update,
            fold_switch=no_update,
            fetch_spinner=None,
            catalog_alert_message=status_alert(
                'Selected row does not match the current mission.',
                'warning',
            ),
            plot_tab_disabled=no_update,
            active_tab=no_update,
            selected_perm=no_update,
            zoom=no_update,
            photometry_choice=no_update,
        )

    try:
        outputs = _load_curve_outputs(
            catalog_row,
            lc_key,
            force_refresh=force_refresh,
            phase_view=phase_view,
            user_tab_id=user_tab_id,
        )
        object_label = catalog_row.get('object_name') or 'object'
        filter_label = catalog_row.get('filter_name') or ''
        status_line = f'Loaded {object_label}'
        if filter_label:
            status_line = f'{status_line} ({filter_label})'
        if force_refresh:
            status_line = f'Re-retrieve complete - {status_line}'
        logger.info("Discovery lightcurve fetch succeeded: %s", status_line)
        return outputs
    except Exception as exc:
        logger.warning('lightcurve_discovery.fetch_lc_discovery_lightcurve: %s', exc)
        return dict(
            plot_alert_message=None,
            fold_controls_style={'display': 'none', 'min-height': '30px'},
            fold_warning_style={'display': 'none'},
            user_tab_id=no_update,
            revision=no_update,
            period_val=no_update,
            epoch_val=no_update,
            mag_switch=no_update,
            fold_switch=no_update,
            fetch_spinner=None,
            catalog_alert_message=status_alert(str(exc), 'warning'),
            plot_tab_disabled=no_update,
            active_tab=no_update,
            selected_perm=no_update,
            zoom=no_update,
            photometry_choice=no_update,
        )


@callback(
    output=dict(
        plot_alert_message=Output('lc_discovery_plot_alert', 'children', allow_duplicate=True),
        fold_controls_style=Output('lc_discovery_fold_controls', 'style', allow_duplicate=True),
        fold_warning_style=Output('lc_discovery_fold_warning_label', 'style', allow_duplicate=True),
        user_tab_id=Output('store_lc_discovery_user_tab_id', 'data', allow_duplicate=True),
        revision=Output('store_lc_discovery_lc_revision', 'data', allow_duplicate=True),
        period_val=Output('lc_discovery_period_input', 'value', allow_duplicate=True),
        epoch_val=Output('lc_discovery_epoch_input', 'value', allow_duplicate=True),
        mag_switch=Output('lc_discovery_mag_switch', 'value', allow_duplicate=True),
        fold_switch=Output('lc_discovery_fold_switch', 'value', allow_duplicate=True),
        fetch_spinner=Output('lc_discovery_catalog_spinner_target', 'children', allow_duplicate=True),
        catalog_alert_message=Output('lc_discovery_catalog_alert', 'children', allow_duplicate=True),
        plot_tab_disabled=Output('lc_discovery_plot_tab', 'disabled', allow_duplicate=True),
        active_tab=Output('lc_discovery_tabs', 'active_tab', allow_duplicate=True),
        selected_perm=Output('store_lc_discovery_selected_perm', 'data', allow_duplicate=True),
        zoom=Output('store_lc_discovery_zoom', 'data', allow_duplicate=True),
        photometry_choice=Output('store_lc_discovery_photometry_choice', 'data', allow_duplicate=True),
    ),
    inputs=dict(handover=Input('store_lc_discovery_handover', 'data')),
    state=dict(
        phase_view=State('lc_discovery_fold_switch', 'value'),
        user_tab_id=State('store_lc_discovery_user_tab_id', 'data'),
    ),
    prevent_initial_call='initial_duplicate',
)
def open_handed_over_lightcurve(handover, phase_view, user_tab_id):
    """Opens a light curve that another page handed over, for example Forced photometry.

    The VOTable is read from the shared server cache, where that page put it; nothing
    is fetched from an archive. It replaces the light curve open in this tab.

    Args:
        handover (str, optional): Id from the link ``/lc_discovery?handover=<id>``.
        phase_view (bool): Current fold switch state.
        user_tab_id (str, optional): Session plot-store key.

    Returns:
        dict: The outputs of ``fetch_lc_discovery_lightcurve``.

    Raises:
        PreventUpdate: When the page was opened without a handover.
    """
    if not handover:
        raise PreventUpdate
    try:
        catalog_row = handover_catalog_row(handover)
        outputs = _load_curve_outputs(
            catalog_row,
            catalog_row['lc_key'],
            force_refresh=False,
            phase_view=phase_view,
            user_tab_id=user_tab_id,
        )
    except Exception as exc:
        logger.warning('lightcurve_discovery.open_handed_over_lightcurve: %s', exc)
        outputs = {key: no_update for key in (
            'fold_controls_style', 'fold_warning_style', 'user_tab_id', 'revision', 'period_val',
            'epoch_val', 'mag_switch', 'fold_switch', 'plot_tab_disabled', 'active_tab',
            'selected_perm', 'zoom', 'photometry_choice',
        )}
        outputs.update(
            plot_alert_message=None,
            fetch_spinner=None,
            catalog_alert_message=status_alert(str(exc), 'warning'),
        )
        return outputs
    logger.info('Discovery opened a handed-over light curve.')
    return outputs


# The handover link is used once: a reload must not replace the curve again. Dash does
# not see history.replaceState, so the page is not rendered again.
clientside_callback(
    """
    function(handover) {
        if (handover) {
            const url = new URL(window.location.href);
            url.searchParams.delete('handover');
            window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash);
        }
        return window.dash_clientside.no_update;
    }
    """,
    Output('store_lc_discovery_clientside', 'data', allow_duplicate=True),
    Input('store_lc_discovery_handover', 'data'),
    prevent_initial_call='initial_duplicate',
)


@callback(
    Output('lc_discovery_graph', 'figure', allow_duplicate=True),
    Input('store_lc_discovery_lc_revision', 'data'),
    Input('lc_discovery_time_axis_switch', 'value'),
    State('store_lc_discovery_user_tab_id', 'data'),
    State('lc_discovery_fold_switch', 'value'),
    State('store_lc_discovery_zoom', 'data'),
    prevent_initial_call='initial_duplicate',
)
def plot_lc_discovery_curve(_revision, time_axis_mode, user_tab_id, phase_view, zoom):
    """Builds the Discovery lightcurve figure from the session cache.

    Orange marks live in the client perm store, not ``CurveDash.selected``.
    After delete, ``uirevision`` changes so zoom is stamped from the zoom store
    when axis, domain, and fold flags match.

    Args:
        _revision (str, optional): Plot revision token.
        time_axis_mode (str): MJD or calendar date axis mode.
        user_tab_id (str, optional): Session cache key.
        phase_view (bool): Whether to show folded phases.
        zoom (dict, optional): Client zoom snapshot.

    Returns:
        dict: Plotly figure dictionary.

    Raises:
        PreventUpdate: When no cached lightcurve is available.
    """
    if not user_tab_id or not has_cached_lc(LC_DISCOVERY_PAGE_NAMESPACE, user_tab_id):
        raise PreventUpdate
    try:
        js_lightcurve = read_serialized_lc(LC_DISCOVERY_PAGE_NAMESPACE, user_tab_id)
        lcd = CurveDash.from_serialized(js_lightcurve)
        fig = build_discovery_figure(
            lcd,
            phase_view=bool(phase_view),
            time_axis_mode=time_axis_mode or TIME_AXIS_MJD,
        )
        apply_zoom_store_to_figure(
            fig,
            zoom,
            time_axis_mode=time_axis_mode or TIME_AXIS_MJD,
            domain=lcd.active_domain or DOMAIN_FLUX,
            extra_tags={'phase': bool(phase_view)},
        )
        set_props('lc_discovery_plot_alert', {'children': None})
        return fig
    except Exception as exc:
        logger.warning('lightcurve_discovery.plot_lc_discovery_curve: %s', exc)
        set_props(
            'lc_discovery_plot_alert',
            {'children': status_alert(str(exc), 'warning')},
        )
        return no_update


@callback(
    Output('store_lc_discovery_lc_revision', 'data', allow_duplicate=True),
    Output('lc_discovery_fold_switch', 'value', allow_duplicate=True),
    Input('lc_discovery_recalc_phase_button', 'n_clicks'),
    Input('lc_discovery_fold_switch', 'value'),
    State('store_lc_discovery_user_tab_id', 'data'),
    State('lc_discovery_period_input', 'value'),
    State('lc_discovery_epoch_input', 'value'),
    prevent_initial_call=True,
)
def fold_or_recalculate_lc_discovery_phase(n_clicks, phase_view, user_tab_id, period, epoch):
    """Folds or recalculates phase for the cached Discovery lightcurve.

    Args:
        n_clicks (int): Recalc Phase button click count.
        phase_view (bool): Fold switch state.
        user_tab_id (str, optional): Session cache key.
        period (str, optional): Period input value.
        epoch (str, optional): Epoch input value relative to ``DISPLAY_EPOCH_JD``.

    Returns:
        tuple: New revision token and optional updated fold switch value.

    Raises:
        PreventUpdate: When inputs are invalid or unchanged.
    """
    if ctx.triggered_id == 'lc_discovery_recalc_phase_button' and n_clicks is None:
        raise PreventUpdate
    try:
        epoch_value = safe_float(epoch, 0)
        period_value = safe_float(period)
        if phase_view and not period_value:
            raise PipeException('Set the period and try again')

        js_lightcurve = read_serialized_lc(LC_DISCOVERY_PAGE_NAMESPACE, user_tab_id)
        lcd = CurveDash.from_serialized(js_lightcurve)
        if lcd.lightcurve is None:
            raise PipeException('recalculate_phase: Please, load a lightcurve first')

        if period_value:
            lcd.period = period_value
            lcd.period_unit = 'd'
        if epoch_value is not None:
            lcd.epoch = epoch_value + DISPLAY_EPOCH_JD
        forget_vsx_source_if_changed(lcd)

        lcd.folded_view = bool(phase_view)
        lcd.recalc_phase()
        write_serialized_lc(LC_DISCOVERY_PAGE_NAMESPACE, user_tab_id, lcd.serialize())
        set_props('lc_discovery_plot_alert', {'children': None})
        return _bump_lc_revision(), no_update
    except Exception as exc:
        logger.warning('lightcurve_discovery.fold_or_recalculate_lc_discovery_phase: %s', exc)
        set_props(
            'lc_discovery_plot_alert',
            {'children': status_alert(str(exc), 'warning')},
        )
        return no_update, False


def _vsx_lookup_name_and_position(lcd: CurveDash, photometry_choice):
    """Returns the name and position used to find the light curve's star in VSX.

    The light curve's own name and position come first; the catalogue row it was
    fetched from fills what is missing.

    Args:
        lcd (CurveDash): Loaded lightcurve.
        photometry_choice (dict, optional): ``store_lc_discovery_photometry_choice`` data.

    Returns:
        tuple: ``(name, ra_deg, dec_deg)``; any of them may be ``None``.
    """
    row = (photometry_choice or {}).get('catalog_row') or {}
    name = lcd.lookup_name or lcd.name or row.get('object_name')
    ra = safe_float(lcd.metadata.get('ra'))
    dec = safe_float(lcd.metadata.get('dec'))
    if ra is None or dec is None:
        ra, dec = safe_float(row.get('ra_deg')), safe_float(row.get('dec_deg'))
    return name, ra, dec


def _time_system_words(lcd: CurveDash) -> str:
    """Returns the light curve's time system for messages (``TCB, BARYCENTER``).

    Args:
        lcd (CurveDash): Loaded lightcurve.

    Returns:
        str: Time scale and reference position, or ``not declared``.
    """
    envelope = (lcd.metadata or {}).get(METADATA_KEY_VO_ENVELOPE) or {}
    suffix = format_timesys_axis_suffix(lcd.timescale, envelope.get('refposition')).strip()
    return suffix[1:-1] if suffix else 'not declared'


@callback(
    output=dict(
        revision=Output('store_lc_discovery_lc_revision', 'data', allow_duplicate=True),
        period_val=Output('lc_discovery_period_input', 'value', allow_duplicate=True),
        epoch_val=Output('lc_discovery_epoch_input', 'value', allow_duplicate=True),
        folding_open=Output('lc_discovery_folding_details', 'open', allow_duplicate=True),
        fold_controls_style=Output('lc_discovery_fold_controls', 'style', allow_duplicate=True),
        fold_warning_style=Output('lc_discovery_fold_warning_label', 'style', allow_duplicate=True),
        plot_alert_message=Output('lc_discovery_plot_alert', 'children', allow_duplicate=True),
    ),
    inputs=dict(n_clicks=Input('lc_discovery_vsx_ephemeris_button', 'n_clicks')),
    state=dict(
        user_tab_id=State('store_lc_discovery_user_tab_id', 'data'),
        photometry_choice=State('store_lc_discovery_photometry_choice', 'data'),
    ),
    running=[(Output('lc_discovery_vsx_ephemeris_button', 'disabled'), True, False)],
    background=True,
    prevent_initial_call=True,
)
def get_lc_discovery_vsx_ephemeris(n_clicks, user_tab_id, photometry_choice):
    """Asks VSX for the period and epoch of the loaded star and puts them on the curve.

    The VSX values replace the period and epoch of the cached ``CurveDash`` and fill the
    Folding inputs (the user asked for them). The epoch is not converted between time
    systems; the message says so.

    Args:
        n_clicks (int): Button click count.
        user_tab_id (str, optional): Session cache key.
        photometry_choice (dict, optional): Catalogue row of the loaded curve.

    Returns:
        dict: New revision, Folding inputs, Folding panel state and message.

    Raises:
        PreventUpdate: When the button was not clicked.
    """
    if not n_clicks:
        raise PreventUpdate
    unchanged = dict(
        revision=no_update,
        period_val=no_update,
        epoch_val=no_update,
        folding_open=no_update,
        fold_controls_style=no_update,
        fold_warning_style=no_update,
    )
    try:
        if not user_tab_id or not has_cached_lc(LC_DISCOVERY_PAGE_NAMESPACE, user_tab_id):
            raise PipeException('Please, load a lightcurve first')
        lcd = CurveDash.from_serialized(read_serialized_lc(LC_DISCOVERY_PAGE_NAMESPACE, user_tab_id))
        if lcd.lightcurve is None:
            raise PipeException('Please, load a lightcurve first')
        name, ra, dec = _vsx_lookup_name_and_position(lcd, photometry_choice)
        match = find_vsx_star(name, ra, dec)
        applied = apply_vsx_ephemeris(lcd, match)
        write_serialized_lc(LC_DISCOVERY_PAGE_NAMESPACE, user_tab_id, lcd.serialize())
        message = vsx_ephemeris_message(match, applied, _time_system_words(lcd))
        logger.info('Discovery VSX ephemeris: %s', message)
        return dict(
            revision=_bump_lc_revision(),
            period_val=lcd.period if lcd.period else None,
            epoch_val=round(_display_epoch_value(lcd), 6),
            folding_open=True,
            fold_controls_style={'display': 'block', 'min-height': '30px'},
            fold_warning_style={'display': 'none'},
            plot_alert_message=status_alert(message, 'info'),
        )
    except Exception as exc:
        logger.warning('lightcurve_discovery.get_lc_discovery_vsx_ephemeris: %s', exc)
        return dict(unchanged, plot_alert_message=status_alert(str(exc), 'warning'))


@callback(
    Output('store_lc_discovery_lc_revision', 'data', allow_duplicate=True),
    Output('lc_discovery_mag_switch', 'value', allow_duplicate=True),
    Input('lc_discovery_mag_switch', 'value'),
    State('store_lc_discovery_user_tab_id', 'data'),
    prevent_initial_call=True,
)
def toggle_lc_discovery_mag_view(show_magnitude, user_tab_id):
    """Switches the cached lightcurve between flux and magnitude domains.

    Args:
        show_magnitude (bool): Mag switch state.
        user_tab_id (str, optional): Session cache key.

    Returns:
        tuple: New revision token and optional corrected switch value.

    Raises:
        PreventUpdate: When no domain change is required.
    """
    if not user_tab_id:
        raise PreventUpdate
    try:
        js_lightcurve = read_serialized_lc(LC_DISCOVERY_PAGE_NAMESPACE, user_tab_id)
        lcd = CurveDash.from_serialized(js_lightcurve)

        desired_domain = DOMAIN_MAG if show_magnitude else DOMAIN_FLUX
        if lcd.active_domain == desired_domain:
            raise PreventUpdate

        # Convert using provider photcal as stored — never reconcile/rewrite.
        if show_magnitude:
            lcd.convert_to_mag()
        else:
            lcd.convert_to_flux()
        write_serialized_lc(LC_DISCOVERY_PAGE_NAMESPACE, user_tab_id, lcd.serialize())
        set_props('lc_discovery_plot_alert', {'children': None})
        return _bump_lc_revision(), no_update
    except PreventUpdate:
        raise
    except Exception as exc:
        logger.warning('lightcurve_discovery.toggle_lc_discovery_mag_view: %s', exc)
        # Same alert style as Processor (warning, not danger): plain British English.
        set_props(
            'lc_discovery_plot_alert',
            {'children': status_alert(str(exc), 'warning')},
        )
        try:
            js_lightcurve = read_serialized_lc(LC_DISCOVERY_PAGE_NAMESPACE, user_tab_id)
            lcd = CurveDash.from_serialized(js_lightcurve)
            return no_update, lcd.active_domain == DOMAIN_MAG
        except Exception:
            return no_update, False


def _column_choice_alert(lcd: CurveDash, choice):
    """Says which time column was used and how many rows were skipped, if anything.

    Args:
        lcd (CurveDash): Freshly built lightcurve with its readiness report.
        choice (ColumnChoice): Columns used.

    Returns:
        dash component or None: Info alert, or ``None`` when there is nothing to say.
    """
    parts = [
        column_choice_message(choice),
        rows_skipped_message((lcd.metadata or {}).get(METADATA_KEY_READINESS)),
    ]
    text = ' '.join(part for part in parts if part)
    return status_alert(text, 'info') if text else None


@callback(
    Output(_COLUMN_IDS['photometry'], 'options'),
    Output(_COLUMN_IDS['photometry'], 'value'),
    Output(_COLUMN_IDS['time'], 'options'),
    Output(_COLUMN_IDS['time'], 'value'),
    Output(_COLUMN_IDS['label'], 'options'),
    Output(_COLUMN_IDS['label'], 'value'),
    Output(_COLUMN_IDS['error'], 'children'),
    Output(_COLUMN_IDS['accept_error'], 'style'),
    Output('lc_discovery_photometry_block', 'style'),
    Input('store_lc_discovery_photometry_choice', 'data'),
    State('store_lc_discovery_user_tab_id', 'data'),
)
def show_lc_discovery_column_choice(stored, user_tab_id):
    """Fills the column selects from the stored choice of the loaded curve.

    The controls are shown whenever a working curve is cached for this session.

    Args:
        stored (dict, optional): ``store_lc_discovery_photometry_choice`` data
            (``catalog_row`` and ``choice``, a ``column_choice_payload``).
        user_tab_id (str, optional): Session cache key.

    Returns:
        tuple: Column select options and values, the error-column text, the style of
        the accept button, and the block style.
    """
    hidden = {'display': 'none'}
    if not stored or not stored.get('choice') or not user_tab_id:
        return (*column_choice_outputs(None), hidden)
    if not has_cached_lc(LC_DISCOVERY_PAGE_NAMESPACE, user_tab_id):
        return (*column_choice_outputs(None), hidden)
    return (*column_choice_outputs(stored['choice']), {})


@callback(
    Output('store_lc_discovery_lc_revision', 'data', allow_duplicate=True),
    Output('store_lc_discovery_photometry_choice', 'data', allow_duplicate=True),
    Output('store_lc_discovery_selected_perm', 'data', allow_duplicate=True),
    Output('store_lc_discovery_zoom', 'data', allow_duplicate=True),
    Output('lc_discovery_photometry_spinner_target', 'children'),
    Input(_COLUMN_IDS['photometry'], 'value'),
    Input(_COLUMN_IDS['time'], 'value'),
    Input(_COLUMN_IDS['label'], 'value'),
    Input(_COLUMN_IDS['accept_error'], 'n_clicks'),
    State('store_lc_discovery_photometry_choice', 'data'),
    State('store_lc_discovery_user_tab_id', 'data'),
    prevent_initial_call=True,
)
def change_lc_discovery_columns(photometry, time, label, _accept_clicks, stored, user_tab_id):
    """Rebuilds the working curve on the columns chosen by the user.

    The cached VOTable is parsed again and ``CurveDash`` is rebuilt on the new
    columns. Point edits are dropped (the valid rows differ between columns);
    period, epoch, and the fold flag are kept from the previous curve.

    Args:
        photometry (str, optional): Photometry select value.
        time (str, optional): Time select value.
        label (str, optional): Label select value.
        _accept_clicks (int, optional): Clicks on the button that accepts the suggested
            error column (trigger only).
        stored (dict, optional): ``store_lc_discovery_photometry_choice`` data
            (``catalog_row`` and ``choice``).
        user_tab_id (str, optional): Session cache key.

    Returns:
        tuple: New revision token, updated store, cleared selection, cleared
        zoom, and an empty child for the spinner slot (the spinner shows while
        this callback runs).

    Raises:
        PreventUpdate: When nothing changes (the selects show the current choice,
            or no curve is loaded).
    """
    if not stored or not stored.get('choice') or not user_tab_id:
        raise PreventUpdate
    request = column_request(
        changed_control(_COLUMN_PREFIX, ctx.triggered_id),
        photometry,
        time,
        label,
        stored['choice'],
    )
    if request is None:
        raise PreventUpdate
    try:
        previous = CurveDash.from_serialized(
            read_serialized_lc(LC_DISCOVERY_PAGE_NAMESPACE, user_tab_id)
        )
        lcd, choice = curvedash_with_choice(
            stored['catalog_row'],
            photometry=request[0],
            time=request[1],
            label=request[2],
            error=request[3],
        )
        lcd.period = previous.period
        lcd.period_unit = previous.period_unit
        lcd.epoch = previous.epoch
        lcd.folded_view = previous.folded_view
        write_serialized_lc(LC_DISCOVERY_PAGE_NAMESPACE, user_tab_id, lcd.serialize())
        set_props('lc_discovery_plot_alert', {'children': _column_choice_alert(lcd, choice)})
        set_props(_COLUMN_IDS['calibration'], {'children': calibration_message(lcd.metadata)})
        logger.info('Discovery columns changed to %s.', request)
        updated = {**stored, 'choice': column_choice_payload(choice)}
        return _bump_lc_revision(), updated, [], None, ''
    except Exception as exc:
        logger.warning('lightcurve_discovery.change_lc_discovery_columns: %s', exc)
        set_props(
            'lc_discovery_plot_alert',
            {'children': status_alert(f'Could not use these columns: {exc}', 'warning')},
        )
        outputs = column_choice_outputs(stored['choice'])
        set_props(_COLUMN_IDS['photometry'], {'value': outputs[1]})
        set_props(_COLUMN_IDS['time'], {'value': outputs[3]})
        set_props(_COLUMN_IDS['label'], {'value': outputs[5]})
        return no_update, no_update, no_update, no_update, no_update


@callback(
    Output('lc_discovery_mag_switch', 'value', allow_duplicate=True),
    Input('store_lc_discovery_lc_revision', 'data'),
    State('store_lc_discovery_user_tab_id', 'data'),
    prevent_initial_call=True,
)
def sync_lc_discovery_mag_switch(_, user_tab_id):
    """Keeps the magnitude switch aligned with the cached active domain.

    Args:
        _ (str, optional): Plot revision token (dependency only).
        user_tab_id (str, optional): Session cache key.

    Returns:
        bool: Whether magnitude view is active.

    Raises:
        PreventUpdate: When no cache entry exists.
    """
    if not user_tab_id:
        raise PreventUpdate
    try:
        js_lightcurve = read_serialized_lc(LC_DISCOVERY_PAGE_NAMESPACE, user_tab_id)
        lcd = CurveDash.from_serialized(js_lightcurve)
        return lcd.active_domain == DOMAIN_MAG
    except Exception:
        raise PreventUpdate


@callback(
    Output('store_lc_discovery_lc_revision', 'data', allow_duplicate=True),
    Output('store_lc_discovery_selected_perm', 'data', allow_duplicate=True),
    Input('lc_discovery_delete_button', 'n_clicks'),
    State('store_lc_discovery_user_tab_id', 'data'),
    State('store_lc_discovery_selected_perm', 'data'),
    prevent_initial_call=True,
)
def delete_lc_discovery_selected_points(n_clicks, user_tab_id, selected_perm):
    """Removes client-marked rows from the session-cached lightcurve.

    Orange marks live in ``store_lc_discovery_selected_perm``. The figure is
    rebuilt afterwards so the cache and Scattergl traces stay aligned.

    Args:
        n_clicks (int): Delete button click count.
        user_tab_id (str, optional): Session cache key.
        selected_perm: Client list of ``perm_index`` values.

    Returns:
        tuple: New revision token and a cleared perm store.

    Raises:
        PreventUpdate: When nothing is marked or deletion would empty the curve.
    """
    if not n_clicks or not user_tab_id:
        raise PreventUpdate
    try:
        marked = normalize_selected_perm_store(selected_perm)
        if not marked:
            set_props(
                'lc_discovery_plot_alert',
                {
                    'children': status_alert(
                        'Select points to delete first.',
                        'warning',
                    ),
                },
            )
            raise PreventUpdate
        js_lightcurve = read_serialized_lc(LC_DISCOVERY_PAGE_NAMESPACE, user_tab_id)
        lcd = CurveDash.from_serialized(js_lightcurve)
        n_before = 0 if lcd.lightcurve is None else len(lcd.lightcurve)
        delete_rows_by_perm_indices(lcd, marked)
        n_after = 0 if lcd.lightcurve is None else len(lcd.lightcurve)
        if n_after == n_before:
            raise PipeException('Marked points were not found in the lightcurve')
        if lcd.lightcurve is None or lcd.lightcurve.empty:
            raise PipeException('Cannot delete all points from the lightcurve')
        write_serialized_lc(LC_DISCOVERY_PAGE_NAMESPACE, user_tab_id, lcd.serialize())
        set_props('lc_discovery_plot_alert', {'children': None})
        logger.info(
            'Discovery deleted %s selected point(s)',
            n_before - n_after,
        )
        return _bump_lc_revision(), []
    except PreventUpdate:
        raise
    except Exception as exc:
        logger.warning('lightcurve_discovery.delete_lc_discovery_selected_points: %s', exc)
        set_props(
            'lc_discovery_plot_alert',
            {'children': status_alert(str(exc), 'warning')},
        )
        raise PreventUpdate


@callback(
    Output('lc_discovery_download', 'data'),
    Input('lc_discovery_download_button', 'n_clicks'),
    State('store_lc_discovery_user_tab_id', 'data'),
    State('lc_discovery_export_format_select', 'value'),
    prevent_initial_call=True,
)
def download_lc_discovery_lightcurve(n_clicks, user_tab_id, table_format):
    """Exports the cached Discovery lightcurve via mission-blind bridge export.

    VOTable kwargs are rebuilt from ``CurveDash`` metadata ingested at fetch time.
    Legacy mission export profiles are not used on this page.

    Args:
        n_clicks (int): Download button click count.
        user_tab_id (str, optional): Session plot-store key.
        table_format (str): Selected export format.

    Returns:
        dict | dash.no_update: Dash download payload.

    Raises:
        PreventUpdate: When the button was not clicked or no cache exists.
    """
    if not n_clicks or not user_tab_id:
        raise PreventUpdate

    try:
        js_lightcurve = read_serialized_lc(LC_DISCOVERY_PAGE_NAMESPACE, user_tab_id)
        lcd = CurveDash.from_serialized(js_lightcurve)
        file_bstring = export_curvedash(lcd, table_format)

        outfile_base = discovery_export_basename(lcd)
        ext = export_file_extension(table_format)
        outfile = f'{outfile_base}.{ext}'

        set_props('lc_discovery_plot_alert', {'children': None})
        return dcc.send_bytes(file_bstring, outfile)
    except Exception as exc:
        logger.warning('lightcurve_discovery.download_lc_discovery_lightcurve: %s', exc)
        set_props(
            'lc_discovery_plot_alert',
            {'children': status_alert(str(exc), 'warning')},
        )
        return no_update


@callback(
    Output('lc_discovery_download_full_button', 'disabled'),
    Input('store_lc_discovery_selected_key', 'data'),
    Input('store_lc_discovery_photometry_choice', 'data'),
)
def toggle_lc_discovery_download_full_button(lc_key, photometry_choice):
    """Enables Download full when a light curve is loaded or a catalogue row is highlighted.

    Args:
        lc_key (str, optional): Serialised fetch handle for the selected row.
        photometry_choice (dict, optional): Loaded curve, with its ``lc_key``.

    Returns:
        bool: ``True`` when there is nothing to download.
    """
    return not ((photometry_choice or {}).get('lc_key') or lc_key)


def _with_ephemeris(payload: bytes, lcd: CurveDash) -> bytes:
    """Adds the period and epoch of the loaded curve to the archive file, with their origin.

    Values that come from the archive file itself are not added again.

    Args:
        payload (bytes): The VOTable of the archive.
        lcd (CurveDash): The loaded curve, made from that file.

    Returns:
        bytes: The file with ``period`` and ``epoch`` PARAMs, otherwise unchanged.
    """
    period_note, epoch_note = ephemeris_notes(lcd)
    period = lcd.period if period_note and period_note != NOTE_FILE else None
    epoch = lcd.epoch if epoch_note and epoch_note != NOTE_FILE else None
    if (lcd.period_unit or 'd') != 'd':
        period = None
    return add_ephemeris_params(
        payload, period_days=period, epoch_jd=epoch, period_note=period_note, epoch_note=epoch_note,
        epoch_converted=epoch_is_converted(lcd),
    )


@callback(
    Output('lc_discovery_download_full', 'data'),
    Input('lc_discovery_download_full_button', 'n_clicks'),
    State('store_lc_discovery_selected_key', 'data'),
    State('store_lc_discovery_photometry_choice', 'data'),
    State('store_lc_discovery_user_tab_id', 'data'),
    prevent_initial_call=True,
)
def download_lc_discovery_full_votable(n_clicks, lc_key, photometry_choice, user_tab_id):
    """Downloads the mission VOTable from ``fetch``, not the plotted ``CurveDash``.

    The VOTable of the loaded curve, which may be one that another page handed over;
    the highlighted catalogue row only when no curve is loaded.

    Args:
        n_clicks (int): Download full button click count.
        lc_key (str, optional): Serialised fetch handle for the selected row.
        photometry_choice (dict, optional): Loaded curve, with its ``lc_key``.
        user_tab_id (str, optional): Session plot-store key for the filename stem.

    Returns:
        dict | dash.no_update: Dash download payload.

    Raises:
        PreventUpdate: When the button was not clicked.
    """
    if not n_clicks:
        raise PreventUpdate

    try:
        loaded_key = (photometry_choice or {}).get('lc_key')
        lc_key = loaded_key or lc_key
        payload = fetch_discovery_votable_bytes(lc_key, force_refresh=False)
        if user_tab_id and has_cached_lc(LC_DISCOVERY_PAGE_NAMESPACE, user_tab_id):
            lcd = CurveDash.from_serialized(
                read_serialized_lc(LC_DISCOVERY_PAGE_NAMESPACE, user_tab_id)
            )
            outfile_base = discovery_export_basename(lcd)
            if loaded_key:
                payload = _with_ephemeris(payload, lcd)
        else:
            outfile_base = 'lc_discovery'
        outfile = f'{outfile_base}_orig.vot'
        set_props('lc_discovery_plot_alert', {'children': None})
        return dcc.send_bytes(payload, outfile)
    except Exception as exc:
        logger.warning('lightcurve_discovery.download_lc_discovery_full_votable: %s', exc)
        set_props(
            'lc_discovery_plot_alert',
            {'children': status_alert(str(exc), 'warning')},
        )
        return no_update


clientside_callback(
    ClientsideFunction(namespace='lcdSelect', function_name='bindGraph'),
    Output('store_lc_discovery_clientside', 'data', allow_duplicate=True),
    Input('lc_discovery_graph', 'figure'),
    Input('store_lc_discovery_selected_perm', 'data'),
    prevent_initial_call=True,
)

clientside_callback(
    ClientsideFunction(namespace='lcdSelect', function_name='mergeSelection'),
    Output('store_lc_discovery_selected_perm', 'data', allow_duplicate=True),
    Input('lc_discovery_graph', 'selectedData'),
    Input('lc_discovery_graph', 'clickData'),
    State('store_lc_discovery_selected_perm', 'data'),
    prevent_initial_call=True,
)

clientside_callback(
    ClientsideFunction(namespace='lcdSelect', function_name='clearSelection'),
    Output('store_lc_discovery_selected_perm', 'data', allow_duplicate=True),
    Input('lc_discovery_unselect_button', 'n_clicks'),
    prevent_initial_call=True,
)

clientside_callback(
    ClientsideFunction(namespace='lcdSelect', function_name='captureZoom'),
    Output('store_lc_discovery_zoom', 'data', allow_duplicate=True),
    Input('lc_discovery_graph', 'relayoutData'),
    State('store_lc_discovery_zoom', 'data'),
    State('lc_discovery_time_axis_switch', 'value'),
    State('lc_discovery_mag_switch', 'value'),
    State('lc_discovery_fold_switch', 'value'),
    prevent_initial_call=True,
)

clientside_callback(
    ClientsideFunction(namespace='lcdSelect', function_name='invalidateZoom'),
    Output('store_lc_discovery_zoom', 'data', allow_duplicate=True),
    Input('lc_discovery_time_axis_switch', 'value'),
    Input('lc_discovery_mag_switch', 'value'),
    Input('lc_discovery_fold_switch', 'value'),
    prevent_initial_call=True,
)



@callback(
    Output('store_lc_discovery_coverage', 'data', allow_duplicate=True),
    Input('lc_discovery_coverage_button', 'n_clicks'),
    State('lc_discovery_target_input', 'value'),
    State('lc_discovery_time_min_input', 'value'),
    State('lc_discovery_time_min_format_select', 'value'),
    State('lc_discovery_time_max_input', 'value'),
    State('lc_discovery_time_max_format_select', 'value'),
    prevent_initial_call=True,
)
def check_lc_discovery_coverage(n_clicks, target, t_min, t_min_format, t_max, t_max_format):
    """Marks the plugins that may have data at the Target position and in the time limits.

    Returns:
        dict: The coverage store; on error only ``error``, and the marks are cleared.
    """
    if not n_clicks:
        raise PreventUpdate
    try:
        bounds = parse_discovery_time_bounds(t_min, t_min_format, t_max, t_max_format)
        ra_deg, dec_deg, label = target_position(target)
        return coverage_store(ra_deg, dec_deg, label, bounds)
    except (PipeException, ImportError, ValueError) as exc:
        logger.warning('lightcurve_discovery.check_lc_discovery_coverage: %s', exc)
        return {'error': str(exc)}


@callback(
    Output('lc_discovery_skymap_modal', 'is_open'),
    Output('lc_discovery_skymap_title', 'children'),
    Output('lc_discovery_skymap_aladin', 'target'),
    Output('lc_discovery_skymap_aladin', 'stars'),
    Output('lc_discovery_skymap_choice', 'options'),
    Output('lc_discovery_skymap_choice', 'value'),
    Output('lc_discovery_skymap_alert', 'children'),
    Input('lc_discovery_skymap_button', 'n_clicks'),
    State('lc_discovery_target_input', 'value'),
    State('lc_discovery_time_min_input', 'value'),
    State('lc_discovery_time_min_format_select', 'value'),
    State('lc_discovery_time_max_input', 'value'),
    State('lc_discovery_time_max_format_select', 'value'),
    State('lc_discovery_mission_switch', 'value'),
    State('store_lc_discovery_coverage', 'data'),
    prevent_initial_call=True,
)
def open_lc_discovery_sky_map(n_clicks, target, t_min, t_min_format, t_max, t_max_format, mission_id,
                              coverage):
    """Opens the Sky map at once; it never resolves a name (see ``known_target_position``).

    With a known position the dots are the answers of Check coverage; without one the map
    opens at RA 0, Dec 0 with blank dots.
    """
    if not n_clicks:
        raise PreventUpdate
    names = {mission.mission_id: mission.display_name for mission in list_missions()}
    try:
        bounds = parse_discovery_time_bounds(t_min, t_min_format, t_max, t_max_format)
        position = known_target_position(target, coverage)
        if position is None:
            answers = [(key, name, None, UNKNOWN_POSITION_REASON) for key, name in names.items()]
        else:
            verdicts = coverage_at(position[0], position[1], bounds.time_start_mjd, bounds.time_end_mjd)
            answers = [(key, names[key], verdict.status, verdict.reason) for key, verdict in verdicts.items()]
    except (PipeException, ImportError, ValueError) as exc:
        logger.warning('lightcurve_discovery.open_lc_discovery_sky_map: %s', exc)
        return False, no_update, no_update, no_update, no_update, no_update, str(exc)
    title, aladin_target, star = map_view(position)
    return True, title, aladin_target, star, choice_options(answers), mission_id, None


@callback(
    Output('lc_discovery_skymap_aladin', 'moc'),
    Input('lc_discovery_skymap_choice', 'value'),
    prevent_initial_call=True,
)
def show_lc_discovery_mission_coverage(mission_id):
    """Draws the sky coverage of the chosen plugin; a new one replaces the old one."""
    mission = {item.mission_id: item for item in list_missions()}.get(mission_id)
    if mission is None:
        return None
    return moc_value(mission.display_name, mission.coverage.spatial)


@callback(
    Output('store_lc_discovery_coverage', 'data', allow_duplicate=True),
    Input('store_lc_discovery_resolved_target', 'data'),
    prevent_initial_call=True,
)
def coverage_after_query(search_metadata):
    """Refreshes the marks after a query, at its centre and in its time limits."""
    meta = search_metadata or {}
    ra_deg, dec_deg = meta.get('centre_ra_deg'), meta.get('centre_dec_deg')
    if ra_deg is None or dec_deg is None:
        raise PreventUpdate
    bounds = DiscoveryTimeBounds(meta.get('time_start_mjd'), meta.get('time_end_mjd'))
    try:
        return coverage_store(float(ra_deg), float(dec_deg), meta.get('user_target') or '', bounds)
    except ImportError as exc:
        logger.warning('lightcurve_discovery.coverage_after_query: %s', exc)
        raise PreventUpdate


@callback(
    Output('lc_discovery_mission_switch', 'options'),
    Output('lc_discovery_coverage_note', 'children'),
    Output('lc_discovery_coverage_error', 'children'),
    Input('store_lc_discovery_coverage', 'data'),
)
def show_lc_discovery_coverage(store):
    """Draws the coverage marks next to the plugins; where they were checked goes in the ``?``."""
    if not store:
        return _mission_radio_options(), 'Not checked yet.', None
    if store.get('error'):
        return _mission_radio_options(), 'Not checked.', store['error']
    when = ''
    t0, t1 = store.get('time_start_mjd'), store.get('time_end_mjd')
    if t0 is not None or t1 is not None:
        when = f", MJD {'…' if t0 is None else f'{t0:g}'} to {'…' if t1 is None else f'{t1:g}'}"
    note = f"Checked at {store.get('label') or 'the position'}{when}."
    return _mission_radio_options(store.get('verdicts')), note, None


@callback(
    Output('lc_discovery_plugin_modal', 'is_open'),
    Output('lc_discovery_plugin_modal_title', 'children'),
    Output('lc_discovery_plugin_modal_body', 'children'),
    Input({'type': 'lc-plugin-help', 'mission': ALL}, 'n_clicks'),
    prevent_initial_call=True,
)
def show_plugin_description(_clicks):
    """Opens the description of the plugin whose ``?`` was clicked."""
    triggered = ctx.triggered[0] if ctx.triggered else {}
    if not triggered.get('value') or not isinstance(ctx.triggered_id, dict):
        raise PreventUpdate  # the list was redrawn, nothing was clicked
    missions = {mission.mission_id: mission for mission in list_missions()}
    mission = missions.get(ctx.triggered_id.get('mission'))
    if mission is None:
        raise PreventUpdate
    return True, mission.display_name, _plugin_description_body(mission)
