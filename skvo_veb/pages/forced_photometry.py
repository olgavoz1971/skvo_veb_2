"""Forced photometry on request: choose a Gaia DR4 star, send a request, come back for the light curves.

All requests go through ``lc_discovery.forced_photometry``; the page is only a form.
The login of a service is typed in this browser tab (session storage), sent with each
request over HTTPS, given to ``lc_discovery`` as ``credentials`` and never stored or
logged on the server. It never goes through a background job.

Styles: ``assets/forced_photometry.css``.
"""

import base64
import logging

import aladin_lite_react_component
import dash_ag_grid as dag
import dash_bootstrap_components as dbc
from dash import (
    ALL,
    Input,
    Output,
    State,
    callback,
    ctx,
    dcc,
    get_relative_path,
    html,
    no_update,
    register_page,
)
from dash.exceptions import PreventUpdate
from lc_discovery.errors import ResultNotReadyError
from lc_discovery.forced_photometry import TaskState, delete, result, status, submit

from skvo_veb.components.message import status_alert
from skvo_veb.utils.sky_map import UNKNOWN_POSITION_REASON, choice_options, map_view, sky_map_window
from skvo_veb.utils.forced_photometry_page import (
    SEARCH_DR3,
    SEARCH_DR4,
    SEARCH_NAME,
    SEARCH_POSITION,
    aladin_shapes,
    aladin_stars,
    coverage_lines,
    coverage_position,
    known_position,
    credentials_from_form,
    entries_from_file,
    find_candidates,
    keep_result,
    kept_result,
    missing_login,
    motion_text,
    neighbour_text,
    position_of_row,
    read_mjd,
    request_summary,
    result_filename,
    search_view,
    services_by_id,
    sky_map_moc,
    star_label,
    ticket_entry,
    tickets_file,
)
from skvo_veb.utils.my_tools import PipeException
from skvo_veb.utils.page_session import SESSION_STORE

logger = logging.getLogger(__name__)

register_page(
    __name__,
    name='Forced photometry',
    order=4,
    path='/forced_photometry',
    title='Forced photometry',
    in_navbar=True,
)

ALADIN_SIZE_PX = 380
# Choices shown preselected on the form; lc_discovery itself has no defaults. ATLAS: reduced
# images give the total flux, the usual choice for a variable star (docs/providers/atlas.md).
OPTION_DEFAULTS = {('atlas', 'image_type'): 'reduced'}
_HIDDEN, _SHOWN = {'display': 'none'}, {'display': 'block'}  # the search step line

_SEARCH_LABELS = {
    SEARCH_POSITION: ('Position', 'RA Dec', '270.89 -30.03'),
    SEARCH_NAME: ('Name (Simbad, VSX)', 'Name', "Barnard's star"),
    SEARCH_DR3: ('Gaia DR3 id', 'Gaia DR3 source_id', ''),
    SEARCH_DR4: ('Gaia DR4 id', 'Gaia DR4 source_id', ''),
}

_NUMBER_2 = {'function': "params.value == null ? '' : params.value.toFixed(2)"}
_NUMBER_3 = {'function': "params.value == null ? '' : params.value.toFixed(3)"}
_NUMBER_6 = {'function': "params.value == null ? '' : params.value.toFixed(6)"}
CANDIDATE_COLUMNS = [
    {'field': 'source_id', 'headerName': 'Gaia DR4 id', 'minWidth': 170},
    {'field': 'g_mag', 'headerName': 'G', 'valueFormatter': _NUMBER_2},
    {'field': 'distance_arcsec', 'headerName': 'Distance, ″', 'valueFormatter': _NUMBER_2},
    # 6 decimals: 0.0036″, far below the pixels of any survey here.
    {'field': 'ra', 'headerName': 'RA, °', 'valueFormatter': _NUMBER_6,
     'headerTooltip': 'ICRS, at the Gaia epoch of the row (ref_epoch)'},
    {'field': 'dec', 'headerName': 'Dec, °', 'valueFormatter': _NUMBER_6,
     'headerTooltip': 'ICRS, at the Gaia epoch of the row (ref_epoch)'},
    {'field': 'pmra', 'headerName': 'pm RA*, mas/yr', 'valueFormatter': _NUMBER_3},
    {'field': 'pmdec', 'headerName': 'pm Dec, mas/yr', 'valueFormatter': _NUMBER_3},
    {'field': 'neighbours', 'headerName': 'Neighbours in 6″'},
    {'field': 'brightest_neighbour_g_mag', 'headerName': 'Brightest, G', 'valueFormatter': _NUMBER_2},
    {'field': 'fits_hint', 'headerName': 'Fits hint',
     'valueFormatter': {'function': "params.value === true ? 'yes' : (params.value === false ? 'no' : '')"}},
]


# --- layout -----------------------------------------------------------------------------


def _field(label, control, help_text=None):
    """One labelled control of a form."""
    children = [html.Label(label, className='fp-label'), control]
    if help_text:
        children.append(html.Div(help_text, className='fp-help'))
    return html.Div(children, className='fp-field')


def _search_panel():
    """Left panel: how to find the star."""
    return html.Div(
        [
            _field(
                'Find the star by',
                dbc.RadioItems(
                    id='fp_search_by',
                    options=[{'label': labels[0], 'value': key} for key, labels in _SEARCH_LABELS.items()],
                    value=SEARCH_POSITION,
                    persistence=True,
                    persistence_type='session',
                ),
            ),
            html.Div(
                [
                    html.Label(id='fp_search_text_label', className='fp-label'),
                    dbc.Input(id='fp_search_text', type='search', size='sm',
                              persistence=True, persistence_type='session'),
                ],
                className='fp-field',
            ),
            _field(
                'Radius, arcsec',
                dbc.Input(id='fp_radius', type='search', inputMode='decimal', value='5', size='sm',
                          persistence=True, persistence_type='session'),
            ),
            html.Div(
                [
                    html.Label('G magnitude, from / to', className='fp-label'),
                    html.Div(
                        [
                            dbc.Input(id='fp_g_from', type='search', inputMode='decimal', size='sm',
                                      persistence=True, persistence_type='session'),
                            dbc.Input(id='fp_g_to', type='search', inputMode='decimal', size='sm',
                                      persistence=True, persistence_type='session'),
                        ],
                        className='fp-pair',
                    ),
                    html.Div('For a search by position: removes the other stars from the list.',
                             className='fp-help'),
                ],
                className='fp-field',
            ),
            html.Div(
                [
                    dbc.Button('Find stars', id='fp_find_button', color='primary', size='sm'),
                    dbc.Button('Cancel', id='fp_cancel_find_button', color='danger', outline=True, size='sm',
                               disabled=True),
                ],
                className='fp-actions',
            ),
            html.Div(id='fp_find_status', className='fp-status', style=_HIDDEN),
            html.Div(id='fp_find_alert'),
            _coverage_tools(),
        ],
        className='fp-side fp-stack',
    )


_COVERAGE_KEY = (('inside', 'may have data'), ('outside', 'no data here'), ('unknown', 'cannot tell'))


def _coverage_tools():
    """Check coverage: a button, its "?" and one dot per service (blank until checked)."""
    help_button = html.Strong(
        '?', id='fp_coverage_help_btn', role='button', tabIndex=0, className='lc-discovery-help-btn',
        **{'aria-label': 'Help: Coverage'},
    )
    popover = dbc.Popover(
        [
            dbc.PopoverHeader('Coverage'),
            dbc.PopoverBody([
                html.Div([
                    html.Span([html.Span(className=f'lc-cov-dot lc-cov-{status}'), text], className='lc-cov-key')
                    for status, text in _COVERAGE_KEY
                ]),
                html.P(
                    'At the position or name typed above (for a Gaia id: the chosen star) and the Time '
                    'of the request, from the coverage each service declares. Green does not mean the '
                    'star is there. Hover a service for the reason. It never stops a request. '
                    'Sky map draws the sky coverage of a service; it marks a typed position, or a name '
                    'once Check coverage or Find stars has found it (it never waits for Simbad).',
                    className='mb-0 mt-1',
                ),
            ]),
        ],
        target='fp_coverage_help_btn', trigger='legacy', placement='bottom',
        className='lc-discovery-help-popover',
    )
    return html.Div(
        [
            html.Div(
                [
                    dbc.Button('Check coverage', id='fp_coverage_button', color='primary', size='sm'),
                    dbc.Button('Sky map', id='fp_skymap_button', color='primary', outline=True, size='sm'),
                    help_button,
                ],
                style={'display': 'flex', 'alignItems': 'center', 'gap': '0.5rem'},
            ),
            popover,
            html.Div(_coverage_marks(None), id='fp_coverage'),
            html.Div(id='fp_skymap_alert', className='fp-warn'),
        ],
        className='fp-field',
    )


def _coverage_marks(lines):
    """One dot and name per service; ``None`` gives blank dots."""
    if lines is None:
        return [
            html.Div([html.Span(className='lc-cov-dot'), service.display_name])
            for service in services_by_id().values()
        ]
    return [
        html.Div([html.Span(className=f'lc-cov-dot lc-cov-{status}'), name], title=reason)
        for name, status, reason in lines
    ]


def _candidates_panel():
    """Middle panel: the candidates, the notes of lc_discovery and the chosen star."""
    return html.Div(
        [
            dag.AgGrid(
                id='fp_candidates',
                columnDefs=CANDIDATE_COLUMNS,
                rowData=[],
                columnSize='responsiveSizeToFit',
                defaultColDef={'filter': True, 'sortable': True},
                dashGridOptions={
                    'theme': 'themeBalham',
                    'animateRows': True,
                    'pagination': True,
                    'paginationPageSize': 10,
                    'rowSelection': {'mode': 'singleRow', 'checkboxes': False, 'enableClickSelection': True},
                    'getRowId': {'function': 'params.data.source_id'},
                },
                className='fp-grid ag-theme-balham',
            ),
            html.Div('Choose one row, or click a star in Aladin. No star is chosen for you.', className='fp-help'),
            html.Div(id='fp_scope', className='fp-warn'),
            html.Ul(id='fp_notes', className='fp-notes'),
            html.Div(id='fp_chosen_card', className='fp-chosen'),
        ],
        className='fp-stack',
    )


def _sky_panel():
    """Right panel: Aladin Lite v2 (the local copy of the component) and the drawings.

    The images are chosen in the Aladin window itself (its layers button).
    """
    legend = [
        html.Span(className='fp-key fp-key-candidate'), 'candidates at 2017.5 ',
        html.Span(className='fp-key fp-key-circle'), '6″ circle ',
        html.Span(className='fp-key fp-key-path'), 'path, a dot every 10 years. ',
        'The images were taken in other years than 2017.5, so a fast star can be far from its marker.',
    ]
    return html.Div(
        [
            aladin_lite_react_component.AladinLiteReactComponent(
                id='fp_aladin',
                width=ALADIN_SIZE_PX,
                height=ALADIN_SIZE_PX,
                fov=0.5,
                target='270.89 -30.03',
                stars=[],
                shapes=[],
            ),
            html.Div(
                [
                    dbc.Switch(id='fp_show_path', label='Path 2000–2030', value=True),
                    dbc.Switch(id='fp_show_circle', label='6″ circle', value=True),
                ],
                className='fp-switch-row',
            ),
            html.Div(legend, className='fp-help'),
        ],
        className='fp-stack',
    )


def _request_box(services):
    """The service, its options (preselected only where OPTION_DEFAULTS says) and the time span."""
    option_blocks = []
    for service in services.values():
        controls = [
            _field(
                option.name.replace('_', ' ').capitalize(),
                dbc.RadioItems(
                    id={'type': 'fp-opt', 'service': service.service_id, 'name': option.name},
                    options=[{'label': choice, 'value': choice} for choice in option.choices],
                    value=OPTION_DEFAULTS.get((service.service_id, option.name)),
                ),
                option.description,
            )
            for option in service.options
        ]
        option_blocks.append(
            html.Div(controls, id={'type': 'fp-opt-box', 'service': service.service_id}, className='fp-stack')
        )
    first = next(iter(services), None)
    return html.Div(
        [
            html.H2('Request', className='fp-box-title'),
            _field(
                'Service',
                dbc.Select(
                    id='fp_service',
                    options=[{'label': item.display_name, 'value': key} for key, item in services.items()],
                    value=first,
                    size='sm',
                ),
            ),
            html.Div(id='fp_service_description', className='fp-help'),
            _field(
                'Name in the files',
                dbc.Input(id='fp_object_name', type='search', size='sm'),
                'The name you searched for. Change it if you chose another star; empty: the Gaia DR4 id.',
            ),
            *option_blocks,
            html.Div(
                [
                    html.Label('Time, MJD, from / to', className='fp-label'),
                    html.Div(
                        [
                            dbc.Input(id='fp_t0', type='search', inputMode='decimal', size='sm', placeholder='start'),
                            dbc.Input(id='fp_t1', type='search', inputMode='decimal', size='sm', placeholder='now'),
                        ],
                        className='fp-pair',
                    ),
                    html.Div('Empty: the whole history.', className='fp-help'),
                ],
                className='fp-field',
            ),
        ],
        className='fp-box fp-stack',
    )


def _account_box(services):
    """The login fields of every service that needs one; only the chosen one is shown."""
    blocks = []
    for service in services.values():
        if not service.requires_credentials:
            continue
        fields = [
            _field(
                field.label,
                dbc.Input(
                    id={'type': 'fp-cred', 'service': service.service_id, 'name': field.name},
                    type='password' if field.secret else 'text',
                    size='sm',
                    autoComplete='current-password' if field.secret else 'username',
                    persistence=True,
                    persistence_type='session',
                ),
            )
            for field in service.credential_fields
        ]
        # Chrome offers to save a password when the page changes. In a form of its own, with a
        # username field, it saves it under that name and not under the star name typed above.
        # A service with a token only gets a hidden username: its display name.
        if not any(not field.secret for field in service.credential_fields):
            fields.insert(0, html.Div(
                dcc.Input(type='text', value=service.display_name, autoComplete='username',
                          readOnly=True),
                hidden=True,
            ))
        blocks.append(
            dbc.Form(
                [
                    html.H2(f'Your {service.display_name.split()[0]} account', className='fp-box-title'),
                    *fields,
                    html.Div(
                        'Kept only in this browser tab, and gone when you close it. Sent with each of your '
                        'requests, never saved on our server.',
                        className='fp-help',
                    ),
                    html.Div(service.credentials_description, className='fp-help'),
                    html.A('Register or get your token', href=service.service_url, target='_blank',
                           rel='noopener noreferrer'),
                ],
                id={'type': 'fp-account', 'service': service.service_id},
                className='fp-stack',
            )
        )
    return html.Div(blocks, className='fp-box fp-stack')


def _send_box():
    """What will be sent, and the button."""
    return html.Div(
        [
            html.H2('What will be sent', className='fp-box-title'),
            html.Pre(id='fp_summary', className='fp-summary'),
            dbc.Button('Send request', id='fp_send_button', color='primary', size='sm', disabled=True),
            html.Div(id='fp_send_alert'),
        ],
        className='fp-box fp-stack',
    )


def _requests_tab():
    """My requests: the tickets kept in this browser."""
    return html.Div(
        [
            html.P(
                'This list is kept in this browser only. Save the tickets to continue on another computer, '
                'or in Python with lc_discovery. A ticket holds your request, never your login.',
                className='fp-help',
            ),
            html.Div(
                [
                    dbc.Button('Check all', id='fp_check_all', color='primary', size='sm'),
                    dbc.Button('Save tickets to a file', id='fp_save_tickets', color='primary', size='sm'),
                    dcc.Upload(
                        dbc.Button('Load tickets', color='secondary', outline=True, size='sm'),
                        id='fp_load_tickets',
                        accept='.json',
                    ),
                ],
                className='fp-actions',
            ),
            html.Div(id='fp_list_alert'),
            html.Div(id='fp_requests', className='fp-stack'),
        ],
        className='fp-stack fp-tab-body',
    )


def layout(**_query):
    """Returns the Forced photometry page.

    Returns:
        dash_bootstrap_components.Container: The page.
    """
    services = services_by_id()
    return dbc.Container(
        [
            html.H1('Forced photometry', className='fp-page-title'),
            html.P(
                'Measures survey images at the position you give. The answer takes minutes to hours; '
                'you can close the page and come back.',
                className='fp-intro',
            ),
            dbc.Tabs(
                [
                    dbc.Tab(
                        html.Div(
                            [
                                html.Div([_search_panel(), _candidates_panel(), _sky_panel()], className='fp-main'),
                                html.Div([_request_box(services), _account_box(services), _send_box()],
                                         className='fp-steps'),
                            ],
                            className='fp-tab-body',
                        ),
                        label='New request',
                        tab_id='fp_new_tab',
                    ),
                    dbc.Tab(_requests_tab(), label='My requests', tab_id='fp_list_tab', id='fp_list_tab'),
                ],
                id='fp_tabs',
                active_tab='fp_new_tab',
            ),
            dcc.Store(id='fp_store_search', **SESSION_STORE),
            dcc.Store(id='fp_store_chosen', **SESSION_STORE),
            dcc.Store(id='fp_store_coverage_position', **SESSION_STORE),
            dcc.Store(id='fp_store_tickets', storage_type='local'),
            dcc.Download(id='fp_download'),
            dcc.Download(id='fp_download_tickets'),
            sky_map_window('fp'),
        ],
        fluid=True,
        className='fp-page',
    )


# --- finding and choosing the star ------------------------------------------------------


@callback(
    Output('fp_search_text_label', 'children'),
    Output('fp_search_text', 'placeholder'),
    Input('fp_search_by', 'value'),
)
def label_search_text(search_by):
    """Names the input after the kind of search."""
    _title, label, example = _SEARCH_LABELS.get(search_by, _SEARCH_LABELS[SEARCH_POSITION])
    return label, example


@callback(
    Output('fp_store_search', 'data'),
    Output('fp_store_chosen', 'data', allow_duplicate=True),
    Output('fp_find_alert', 'children'),
    Input('fp_find_button', 'n_clicks'),
    State('fp_search_by', 'value'),
    State('fp_search_text', 'value'),
    State('fp_radius', 'value'),
    State('fp_g_from', 'value'),
    State('fp_g_to', 'value'),
    running=[
        (Output('fp_find_button', 'disabled'), True, False),
        (Output('fp_cancel_find_button', 'disabled'), False, True),
    ],
    cancel=[Input('fp_cancel_find_button', 'n_clicks')],
    progress=[Output('fp_find_status', 'children'), Output('fp_find_status', 'style')],
    progress_default=('', _HIDDEN),
    background=True,
    prevent_initial_call=True,
)
def find_stars(set_progress, _clicks, search_by, text, radius, g_from, g_to):
    """Asks Simbad, VSX and Gaia DR4 for the candidates, showing each step. No login passes through here."""
    try:
        found = find_candidates(
            search_by, text, radius, g_from, g_to,
            status=lambda message: set_progress((message, _SHOWN)),
        )
    except PipeException as exc:
        return no_update, no_update, status_alert(str(exc), 'warning')
    message = None if found['rows'] else status_alert('No Gaia DR4 star found. See the notes.', 'info')
    return found, None, message


@callback(Output('fp_object_name', 'value'), Input('fp_store_search', 'data'))
def fill_object_name(found):
    """Offers the searched name for the files; the user can change it."""
    if not found:
        raise PreventUpdate
    return found.get('object_name', '')


@callback(
    Output('fp_candidates', 'rowData'),
    Output('fp_candidates', 'selectedRows'),
    Output('fp_notes', 'children'),
    Output('fp_scope', 'children'),
    Output('fp_aladin', 'stars'),
    Output('fp_aladin', 'target'),
    Output('fp_aladin', 'fov'),
    Input('fp_store_search', 'data'),
    State('fp_store_chosen', 'data'),
)
def show_candidates(found, chosen):
    """Shows the candidates in the grid and in Aladin, also after a return to the page."""
    if not found:
        raise PreventUpdate
    rows = found['rows']
    selected = [row for row in rows if chosen and row['source_id'] == chosen['source_id']]
    target, fov = search_view(found)
    notes = [html.Li(note) for note in found['notes']]
    return (
        rows, selected, notes, found.get('scope', ''), aladin_stars(rows), target or no_update, fov or no_update
    )


@callback(
    Output('fp_store_chosen', 'data', allow_duplicate=True),
    Input('fp_candidates', 'selectedRows'),
    State('fp_store_chosen', 'data'),
    prevent_initial_call=True,
)
def choose_from_grid(selected, chosen):
    """The row the user chose is the star of the request."""
    row = selected[0] if selected else None
    if (row or {}).get('source_id') == (chosen or {}).get('source_id'):
        raise PreventUpdate
    return row


@callback(
    Output('fp_candidates', 'selectedRows', allow_duplicate=True),
    Input('fp_aladin', 'selectedStar'),
    State('fp_candidates', 'rowData'),
    State('fp_store_chosen', 'data'),
    prevent_initial_call=True,
)
def choose_from_sky(star, rows, chosen):
    """A click on a star in Aladin selects its row."""
    name = (star or {}).get('name')
    if not name or name == (chosen or {}).get('source_id'):
        raise PreventUpdate
    selected = [row for row in rows or [] if row['source_id'] == name]
    if not selected:
        raise PreventUpdate
    return selected


@callback(
    Output('fp_aladin', 'shapes'),
    Output('fp_aladin', 'selectedStar', allow_duplicate=True),
    Output('fp_chosen_card', 'children'),
    Input('fp_store_chosen', 'data'),
    Input('fp_show_path', 'value'),
    Input('fp_show_circle', 'value'),
    State('fp_aladin', 'selectedStar'),
    prevent_initial_call='initial_duplicate',
)
def show_chosen_star(row, show_path, show_circle, star):
    """Draws the chosen star and describes it."""
    shapes = aladin_shapes(row, circle=bool(show_circle), path=bool(show_path))
    if not row:
        return shapes, no_update, None
    same = (star or {}).get('name') == row['source_id']
    selected = no_update if same else {'name': row['source_id'], 'ra': row['ra'], 'dec': row['dec']}
    title = f"Gaia DR4 {row['source_id']}" + ('' if row.get('g_mag') is None else f", G = {row['g_mag']:.2f}")
    card = [
        html.Div(title, className='fp-label'),
        html.Div(f"RA, Dec {row['ra']!r}, {row['dec']!r} at epoch {row['ref_epoch']!r}"),
        html.Div(motion_text(row)),
    ]
    warning = neighbour_text(row)
    if warning:
        card.append(html.Div(warning, className='fp-warn'))
    return shapes, selected, card


# --- the request ------------------------------------------------------------------------


@callback(
    Output({'type': 'fp-opt-box', 'service': ALL}, 'className'),
    Output({'type': 'fp-account', 'service': ALL}, 'className'),
    Output('fp_service_description', 'children'),
    Input('fp_service', 'value'),
    State({'type': 'fp-opt-box', 'service': ALL}, 'id'),
    State({'type': 'fp-account', 'service': ALL}, 'id'),
)
def show_service_fields(service_id, option_ids, account_ids):
    """Shows the options and the login fields of the chosen service only."""
    service = services_by_id().get(service_id)

    def visible(ids):
        return ['fp-stack' if item['service'] == service_id else 'fp-stack d-none' for item in ids]

    return visible(option_ids), visible(account_ids), service.description if service else ''


def _chosen_options(service_id, values, ids):
    """The option values of one service, by option name."""
    return {item['name']: value for item, value in zip(ids, values) if item['service'] == service_id}


@callback(
    Output('fp_coverage', 'children'),
    Output('fp_store_coverage_position', 'data'),
    Input('fp_coverage_button', 'n_clicks'),
    Input('fp_store_chosen', 'data'),
    Input('fp_t0', 'value'),
    Input('fp_t1', 'value'),
    Input('fp_search_by', 'value'),
    Input('fp_search_text', 'value'),
    prevent_initial_call=True,
)
def check_coverage_of_services(_clicks, row, t0, t1, search_by, text):
    """Checks on a click of Check coverage; another star, time or typed text blanks the dots.

    The checked position is kept with the typed text, so that the Sky map can use it
    without resolving the name again.
    """
    if ctx.triggered_id != 'fp_coverage_button':
        return _coverage_marks(None), no_update
    try:
        ra_deg, dec_deg = coverage_position(search_by, text, row)
        start, end = read_mjd(t0, 'The start'), read_mjd(t1, 'The end')
    except PipeException as exc:
        return [html.Div(str(exc), className='fp-warn'), *_coverage_marks(None)], no_update
    checked = {'search_by': search_by, 'text': (text or '').strip(), 'ra_deg': ra_deg, 'dec_deg': dec_deg}
    return [
        html.Div(f'at {ra_deg:.4f}, {dec_deg:+.4f}', className='fp-help'),
        *_coverage_marks(coverage_lines(ra_deg, dec_deg, start, end)),
    ], checked


@callback(
    Output('fp_skymap_modal', 'is_open'),
    Output('fp_skymap_title', 'children'),
    Output('fp_skymap_aladin', 'target'),
    Output('fp_skymap_aladin', 'stars'),
    Output('fp_skymap_choice', 'options'),
    Output('fp_skymap_choice', 'value'),
    Output('fp_skymap_alert', 'children'),
    Input('fp_skymap_button', 'n_clicks'),
    State('fp_store_chosen', 'data'),
    State('fp_t0', 'value'),
    State('fp_t1', 'value'),
    State('fp_search_by', 'value'),
    State('fp_search_text', 'value'),
    State('fp_service', 'value'),
    State('fp_store_coverage_position', 'data'),
    State('fp_store_search', 'data'),
    prevent_initial_call=True,
)
def open_sky_map(_clicks, row, t0, t1, search_by, text, service_id, checked, found):
    """Opens the Sky map at once; it never resolves a name (see ``known_position``).

    With a known position the dots are the answers of Check coverage; without one the map
    opens at RA 0, Dec 0 with blank dots.
    """
    try:
        position = known_position(search_by, text, row, (checked, found))
        start, end = read_mjd(t0, 'The start'), read_mjd(t1, 'The end')
    except PipeException as exc:
        return False, no_update, no_update, no_update, no_update, no_update, str(exc)
    services = services_by_id()
    if position is None:
        answers = [(key, service.display_name, None, UNKNOWN_POSITION_REASON) for key, service in services.items()]
    else:
        keys = {service.display_name: key for key, service in services.items()}
        answers = [(keys[name], name, status, reason)
                   for name, status, reason in coverage_lines(position[0], position[1], start, end)]
    title, target, star = map_view(position)
    return True, title, target, star, choice_options(answers), service_id, None


@callback(Output('fp_skymap_aladin', 'moc'), Input('fp_skymap_choice', 'value'), prevent_initial_call=True)
def show_service_coverage(service_id):
    """Draws the sky coverage of the chosen service; a new one replaces the old one."""
    if not service_id:
        return None
    return sky_map_moc(service_id)


@callback(
    Output('fp_summary', 'children'),
    Output('fp_send_button', 'disabled'),
    Input('fp_store_chosen', 'data'),
    Input('fp_service', 'value'),
    Input({'type': 'fp-opt', 'service': ALL, 'name': ALL}, 'value'),
    Input('fp_t0', 'value'),
    Input('fp_t1', 'value'),
    State({'type': 'fp-opt', 'service': ALL, 'name': ALL}, 'id'),
)
def summarise_request(row, service_id, option_values, t0, t1, option_ids):
    """Shows exactly what will be sent. Send stays off until the star and the required options are chosen."""
    service = services_by_id().get(service_id)
    options = _chosen_options(service_id, option_values, option_ids)
    try:
        start, end = read_mjd(t0, 'The start'), read_mjd(t1, 'The end')
    except PipeException as exc:
        return str(exc), True
    text = request_summary(service, row, options, start, end)
    ready = row is not None and service is not None and all(
        options.get(option.name) for option in service.options if option.required
    )
    return text, not ready


def _login_for(service, values, ids):
    """The ``credentials`` of one call, from the login fields of the form."""
    typed = {item['name']: value for item, value in zip(ids, values) if item['service'] == service.service_id}
    return credentials_from_form(service, typed), missing_login(service, typed)


@callback(
    Output('fp_store_tickets', 'data', allow_duplicate=True),
    Output('fp_send_alert', 'children'),
    Output('fp_tabs', 'active_tab'),
    Input('fp_send_button', 'n_clicks'),
    State('fp_store_chosen', 'data'),
    State('fp_object_name', 'value'),
    State('fp_service', 'value'),
    State({'type': 'fp-opt', 'service': ALL, 'name': ALL}, 'value'),
    State({'type': 'fp-opt', 'service': ALL, 'name': ALL}, 'id'),
    State('fp_t0', 'value'),
    State('fp_t1', 'value'),
    State({'type': 'fp-cred', 'service': ALL, 'name': ALL}, 'value'),
    State({'type': 'fp-cred', 'service': ALL, 'name': ALL}, 'id'),
    State('fp_store_tickets', 'data'),
    prevent_initial_call=True,
)
def send_request(_clicks, row, object_name, service_id, option_values, option_ids, t0, t1,
                 login_values, login_ids, entries):
    """Sends the request with the login of the form, and keeps the ticket in this browser."""
    service = services_by_id().get(service_id)
    if not row or service is None:
        raise PreventUpdate
    login, missing = _login_for(service, login_values, login_ids)
    if service.requires_credentials and missing:
        return no_update, status_alert(f"Type your {', '.join(missing)} first.", 'warning'), no_update
    try:
        position = position_of_row(row, star_label(row, str(object_name or '').strip()))
        ticket = submit(
            service_id,
            position,
            time_start_mjd=read_mjd(t0, 'The start'),
            time_end_mjd=read_mjd(t1, 'The end'),
            credentials=login,
            **{name: value for name, value in _chosen_options(service_id, option_values, option_ids).items() if value},
        )
        entry = ticket_entry(ticket)
    except (PipeException, ValueError) as exc:
        logger.warning('Forced photometry request was not sent: %s', type(exc).__name__)
        return no_update, status_alert(str(exc), 'warning'), no_update
    logger.info('Forced photometry request sent to %s.', service_id)
    alert = status_alert(f"Sent to {service.display_name}. The ticket is in My requests.", 'success')
    return [entry, *(entries or [])], alert, 'fp_list_tab'


# --- my requests ------------------------------------------------------------------------


def _button(label, kind, entry_id, color='primary', outline=False):
    """A small button of one entry."""
    return dbc.Button(label, id={'type': kind, 'index': entry_id}, color=color, outline=outline, size='sm')


def _results_table(entry):
    """The light curves of a result, with their actions."""
    if not entry.get('results'):
        return None
    header = html.Tr([html.Th('Filter'), html.Th('Points'), html.Th('quality_flag = 0'), html.Th('')])
    body = []
    for item in entry['results']:
        index = f"{entry['id']}|{item['filter']}"
        good = '' if item.get('n_good') is None else str(item['n_good'])
        if item.get('handover'):
            discovery = dbc.Button(
                'Open in Discovery',
                href=get_relative_path(f"/lc_discovery?handover={item['handover']}"),
                target='_blank',
                external_link=True,
                color='primary',
                size='sm',
            )
        else:  # a result kept before links existed
            discovery = html.Span('Press "Get result" again to open it in Discovery.', className='fp-help')
        actions = html.Div([discovery, _button('Download VOTable', 'fp-download', index)], className='fp-actions')
        body.append(html.Tr([html.Td(item['filter']), html.Td(item['n_points']), html.Td(good), html.Td(actions)]))
    return dbc.Table([html.Thead(header), html.Tbody(body)], size='sm', className='fp-results')


def _entry_card(entry, services):
    """One request of the list."""
    service = services.get(entry['service_id'])
    actions = [_button('Check', 'fp-check', entry['id'])]
    if entry['state'] == TaskState.FINISHED.value:
        actions.append(_button('Get result', 'fp-result', entry['id']))
    actions.append(_button('Forget', 'fp-forget', entry['id'], color='secondary', outline=True))
    if service is not None and service.supports_delete:
        actions.append(
            dcc.ConfirmDialogProvider(
                dbc.Button(f"Delete at {entry['service'].split()[0]}", color='danger', outline=True, size='sm'),
                id={'type': 'fp-delete', 'index': entry['id']},
                message='This deletes the task and its result at the service. Continue?',
            )
        )
    state = entry['state'] + (f": {entry['message']}" if entry.get('message') else '')
    return html.Div(
        [
            html.Div(
                [
                    html.Span(entry['star'], className='fp-label'),
                    html.Span(entry['service']),
                    html.Span(entry['request']),
                    html.Span(f"sent {entry['sent_utc']} UTC"),
                    html.Span(state, className=f"fp-state fp-state-{entry['state'].replace(' ', '-')}"),
                ],
                className='fp-entry-head',
            ),
            html.Div(actions, className='fp-actions'),
            _results_table(entry),
            html.Ul([html.Li(note) for note in entry.get('notes', [])], className='fp-notes'),
        ],
        className='fp-box fp-stack',
    )


@callback(
    Output('fp_requests', 'children'),
    Output('fp_list_tab', 'label'),
    Input('fp_store_tickets', 'data'),
)
def show_requests(entries):
    """Draws the list of requests."""
    entries = entries or []
    services = services_by_id()
    children = [_entry_card(entry, services) for entry in entries] or html.P('No requests yet.', className='fp-help')
    return children, f'My requests ({len(entries)})' if entries else 'My requests'


def _clicked():
    """Whether the callback was started by a real click, not by a new button on the page."""
    return bool(ctx.triggered_id) and any(item.get('value') for item in ctx.triggered)


@callback(
    Output('fp_store_tickets', 'data', allow_duplicate=True),
    Output('fp_list_alert', 'children', allow_duplicate=True),
    Input({'type': 'fp-check', 'index': ALL}, 'n_clicks'),
    Input({'type': 'fp-result', 'index': ALL}, 'n_clicks'),
    Input({'type': 'fp-forget', 'index': ALL}, 'n_clicks'),
    Input({'type': 'fp-delete', 'index': ALL}, 'submit_n_clicks'),
    Input('fp_check_all', 'n_clicks'),
    State('fp_store_tickets', 'data'),
    State({'type': 'fp-cred', 'service': ALL, 'name': ALL}, 'value'),
    State({'type': 'fp-cred', 'service': ALL, 'name': ALL}, 'id'),
    prevent_initial_call=True,
)
def act_on_request(_check, _result, _forget, _delete, _check_all, entries, login_values, login_ids):
    """Check, get the result, forget, or delete at the service, with the login of the form."""
    if not _clicked() or not entries:
        raise PreventUpdate
    trigger = ctx.triggered_id
    if trigger == 'fp_check_all':
        kind, targets = 'fp-check', [entry['id'] for entry in entries]
    else:
        kind, targets = trigger['type'], [trigger['index']]
    if kind == 'fp-forget':
        return [entry for entry in entries if entry['id'] not in targets], None
    services = services_by_id()
    updated, messages = [], []
    for entry in entries:
        if entry['id'] not in targets:
            updated.append(entry)
            continue
        entry = dict(entry)
        service = services.get(entry['service_id'])
        if service is None:
            messages.append(f"{entry['star']}: the service {entry['service_id']} is not available here.")
            updated.append(entry)
            continue
        login, missing = _login_for(service, login_values, login_ids)
        if service.requires_credentials and missing:
            messages.append(f"Type your {', '.join(missing)} on the New request tab first.")
            updated.append(entry)
            continue
        try:
            if kind == 'fp-check':
                answer = status(entry['ticket'], credentials=login)
                entry['state'], entry['message'] = answer.state.value, answer.message
            elif kind == 'fp-result':
                answer = result(entry['ticket'], credentials=login)
                entry['results'] = [keep_result(entry, curve) for curve in answer.light_curves]
                entry['notes'] = list(answer.notes)
            elif kind == 'fp-delete':
                delete(entry['ticket'], credentials=login)
                messages.append(f"{entry['star']}: deleted at {service.display_name}.")
                continue  # gone from the list too
        except ResultNotReadyError as exc:
            entry['message'] = str(exc)
        except (PipeException, ValueError) as exc:
            logger.warning('Forced photometry %s failed: %s', kind, type(exc).__name__)
            messages.append(f"{entry['star']}: {exc}")
        updated.append(entry)
    alert = status_alert(' '.join(messages), 'warning') if messages else None
    return updated, alert


def _entry_and_filter(entries, index):
    """The entry and the filter named by a button of a result."""
    entry_id, _, filter_name = index.partition('|')
    entry = next((item for item in entries or [] if item['id'] == entry_id), None)
    if entry is None:
        raise PreventUpdate
    return entry, filter_name


@callback(
    Output('fp_download', 'data'),
    Output('fp_list_alert', 'children', allow_duplicate=True),
    Input({'type': 'fp-download', 'index': ALL}, 'n_clicks'),
    State('fp_store_tickets', 'data'),
    prevent_initial_call=True,
)
def download_light_curve(_clicks, entries):
    """Downloads one light curve as the service gave it, through lc_discovery."""
    if not _clicked():
        raise PreventUpdate
    entry, filter_name = _entry_and_filter(entries, ctx.triggered_id['index'])
    item = next((result for result in entry.get('results', []) if result['filter'] == filter_name), {})
    try:
        payload = kept_result(item)
    except PipeException as exc:
        return no_update, status_alert(str(exc), 'warning')
    return dcc.send_bytes(payload, result_filename(entry, filter_name)), None


@callback(
    Output('fp_download_tickets', 'data'),
    Input('fp_save_tickets', 'n_clicks'),
    State('fp_store_tickets', 'data'),
    prevent_initial_call=True,
)
def save_tickets(_clicks, entries):
    """Saves the tickets; they hold the requests, never a login."""
    if not entries:
        raise PreventUpdate
    return dict(content=tickets_file(entries), filename='forced_photometry_tickets.json')


@callback(
    Output('fp_store_tickets', 'data', allow_duplicate=True),
    Output('fp_list_alert', 'children', allow_duplicate=True),
    Input('fp_load_tickets', 'contents'),
    State('fp_store_tickets', 'data'),
    prevent_initial_call=True,
)
def load_tickets(contents, entries):
    """Adds the tickets of a file to the list; their state is not checked yet."""
    if not contents:
        raise PreventUpdate
    try:
        content = base64.b64decode(contents.partition(',')[2])
        new, problems = entries_from_file(content, entries or [])
    except (PipeException, ValueError) as exc:
        return no_update, status_alert(str(exc), 'warning')
    text = f'{len(new)} ticket(s) added.' + (' ' + ' '.join(problems) if problems else '')
    return [*(entries or []), *new], status_alert(text, 'warning' if problems else 'info')
