"""GP page: the upload keeps the file, and a column select reads it again.

Uses the two-band (G + BP) Gaia-like VOTable of ``test_column_choice``. The
transport ``flag`` series is the chosen label column.
"""

from __future__ import annotations

import base64
import json
from types import SimpleNamespace

import pytest
from dash.exceptions import PreventUpdate

from skvo_veb.components.column_choice import NO_LABEL_OPTION
from skvo_veb.tests.test_column_choice import BP_EMPTY, N_ROWS, _two_band_votable
from skvo_veb.utils.lc_session_cache import reset_lc_user_cache_for_tests

TAB = "test-tab"


@pytest.fixture
def page(tmp_path, monkeypatch):
    """The GP page module, with the session cache in a temporary directory."""
    monkeypatch.setenv("USER_CACHE_DIR", str(tmp_path))
    reset_lc_user_cache_for_tests()
    import skvo_veb  # noqa: F401  (creates the Dash app the page registers with)
    import skvo_veb.pages.gp_for_oc as module

    def trigger(component_id):
        monkeypatch.setattr(module.dash, "ctx", SimpleNamespace(triggered_id=component_id))

    module.trigger = trigger
    yield module
    reset_lc_user_cache_for_tests()


def _upload(page):
    page.trigger("upload-lc")
    contents = "data:application/xml;base64," + base64.b64encode(_two_band_votable()).decode()
    return page.upload_lc(contents, None, None, None, None, "gaia_two_band.vot", None, TAB)


def _packet(page) -> dict:
    return json.loads(page._read_gp_transport_json(TAB))


def test_upload_packs_the_first_set_with_the_label_as_flag(page):
    result = _upload(page)
    assert result[-7] == "g_mag" and result[-5] == "g_obs_time" and result[-3] == "source_id"
    packet = _packet(page)
    assert packet["schema"] == {
        "time": "g_obs_time", "value": "g_mag", "error": "g_mag_error", "flag": "source_id",
    }
    assert len(packet["data"]) == N_ROWS


def test_switching_band_reads_the_stored_file(page):
    _upload(page)
    page.trigger(page._GP_COLUMN_IDS["photometry"])
    result = page.upload_lc(None, "bp_flux", "g_obs_time", "source_id", None, None, None, TAB)
    packet = _packet(page)
    assert packet["schema"]["time"] == "bp_obs_time"
    assert packet["schema"]["error"] == "bp_flux_error"
    assert len(packet["data"]) == N_ROWS - len(BP_EMPTY)
    assert f"{len(BP_EMPTY)} rows without a value in bp_obs_time were skipped." in str(result[6])


def test_label_choice_sets_the_flag(page):
    _upload(page)
    page.trigger(page._GP_COLUMN_IDS["label"])
    page.upload_lc(None, "g_mag", "g_obs_time", "transit_acq_flags", None, None, None, TAB)
    assert _packet(page)["schema"]["flag"] == "transit_acq_flags"
    page.upload_lc(None, "g_mag", "g_obs_time", NO_LABEL_OPTION, None, None, None, TAB)
    assert _packet(page)["schema"]["flag"] is None


def test_selects_showing_the_current_choice_do_nothing(page):
    _upload(page)
    page.trigger(page._GP_COLUMN_IDS["time"])
    with pytest.raises(PreventUpdate):
        page.upload_lc(None, "g_mag", "g_obs_time", "source_id", None, None, None, TAB)


def test_restore_refills_the_selects(page):
    _upload(page)
    restored = page.restore_gp_column_choice(TAB)
    assert restored[1] == "g_mag" and restored[3] == "g_obs_time"


def test_failed_switch_keeps_the_curve_and_puts_the_selects_back(page):
    _upload(page)
    page.trigger(page._GP_COLUMN_IDS["photometry"])
    result = page.upload_lc(None, "source_id", "g_obs_time", "source_id", None, None, None, TAB)
    assert "Could not use these columns" in str(result[6])
    assert result[-7] == "g_mag"
    assert len(_packet(page)["data"]) == N_ROWS
