"""Light curve processor: the upload keeps the file, and a column select reads it again.

Uses the two-band (G + BP) Gaia-like VOTable of ``test_column_choice``.
"""

from __future__ import annotations

import base64
from types import SimpleNamespace

import pytest
from dash.exceptions import PreventUpdate

from skvo_veb.components.column_choice import NO_LABEL_OPTION
from skvo_veb.tests.test_column_choice import BP_EMPTY, N_ROWS, _two_band_votable
from skvo_veb.utils.curve_dash import CurveDash
from skvo_veb.utils.lc_session_cache import read_serialized_lc, reset_lc_user_cache_for_tests

TAB = "test-tab"
N_OUTPUTS = 36  # outputs of ``upload_lightcurve``
UPLOAD_ID = "lc-processor-upload-lc"


@pytest.fixture
def page(tmp_path, monkeypatch):
    """The processor page module, with the session cache in a temporary directory."""
    monkeypatch.setenv("USER_CACHE_DIR", str(tmp_path))
    reset_lc_user_cache_for_tests()
    import skvo_veb  # noqa: F401  (creates the Dash app the page registers with)
    import skvo_veb.pages.lightcurve_processor as module

    def trigger(component_id):
        monkeypatch.setattr(
            module,
            "ctx",
            SimpleNamespace(triggered_id=component_id, outputs_list=[None] * N_OUTPUTS),
        )

    module.trigger = trigger
    module.props = {}  # set_props needs a Dash request; the values are kept here instead
    monkeypatch.setattr(module, "set_props", lambda cid, value: module.props.setdefault(cid, value))
    yield module
    reset_lc_user_cache_for_tests()


def _columns(result) -> dict:
    """Picks the column controls out of the upload callback result."""
    phot_opts, phot, time_opts, time, label_opts, label, error, _button = result[-8:]
    return {
        "photometry": phot, "time": time, "label": label, "error": error,
        "photometry_options": [o["value"] for o in phot_opts],
        "time_options": [o["value"] for o in time_opts],
        "label_options": [o["value"] for o in label_opts],
    }


def _upload(page):
    page.trigger(UPLOAD_ID)
    contents = "data:application/xml;base64," + base64.b64encode(_two_band_votable()).decode()
    return page.upload_lightcurve(contents, None, None, None, None, "gaia_two_band.vot", TAB)


def _curve(page) -> CurveDash:
    return CurveDash.from_serialized(read_serialized_lc(page.PAGE_NAMESPACE, TAB))


def test_upload_plots_the_first_set_and_lists_the_choices(page):
    columns = _columns(_upload(page))
    assert (columns["photometry"], columns["time"], columns["label"]) == (
        "g_mag", "g_obs_time", "source_id",
    )
    assert columns["photometry_options"] == ["g_mag", "bp_mag", "g_flux", "bp_flux"]
    assert columns["time_options"] == ["g_obs_time", "bp_obs_time"]
    assert columns["label_options"] == ["source_id", "transit_acq_flags", NO_LABEL_OPTION]
    assert columns["error"].startswith(
        "Error column: g_mag_error, calculated (the file has none). Uncertainty of g_mag, "
        "derived by volightcurve from g_flux_error and g_flux"
    )
    assert len(_curve(page).lightcurve) == N_ROWS


def test_switching_band_reads_the_stored_file_with_its_own_time(page):
    _upload(page)
    page.trigger(page._COLUMN_IDS["photometry"])
    result = page.upload_lightcurve(None, "bp_flux", "g_obs_time", "source_id", None, None, TAB)
    columns = _columns(result)
    assert (columns["photometry"], columns["time"]) == ("bp_flux", "bp_obs_time")
    assert columns["error"] == "Error column: bp_flux_error"
    assert len(_curve(page).lightcurve) == N_ROWS - len(BP_EMPTY)
    alert_text = str(result[5])
    assert f"{len(BP_EMPTY)} rows without a value in bp_obs_time were skipped." in alert_text


def test_no_label(page):
    _upload(page)
    page.trigger(page._COLUMN_IDS["label"])
    result = page.upload_lightcurve(None, "g_mag", "g_obs_time", NO_LABEL_OPTION, None, None, TAB)
    assert _columns(result)["label"] == NO_LABEL_OPTION
    assert "label_column_name" not in _curve(page).metadata


def test_selects_showing_the_current_choice_do_nothing(page):
    """After a page reload the restored selects must not reset the page."""
    _upload(page)
    page.trigger(page._COLUMN_IDS["photometry"])
    with pytest.raises(PreventUpdate):
        page.upload_lightcurve(None, "g_mag", "g_obs_time", "source_id", None, None, TAB)


def test_restore_refills_the_selects(page):
    _upload(page)
    restored = page.restore_processor_column_choice(TAB)
    assert restored[1] == "g_mag" and restored[3] == "g_obs_time"


def test_failed_switch_keeps_the_curve_and_puts_the_selects_back(page):
    _upload(page)
    page.trigger(page._COLUMN_IDS["photometry"])
    result = page.upload_lightcurve(None, "source_id", "g_obs_time", "source_id", None, None, TAB)
    assert "Could not use these columns" in str(result[5])
    assert _columns(result)["photometry"] == "g_mag"
    assert len(_curve(page).lightcurve) == N_ROWS
