"""Discovery page: the same column choice as the upload pages.

The fetch is replaced by the two-band (G + BP) Gaia-like VOTable of
``test_column_choice``; nothing goes to the network.
"""

from __future__ import annotations

import io
from types import SimpleNamespace

import pytest
from dash.exceptions import PreventUpdate

from skvo_veb.components.column_choice import NO_LABEL_OPTION, column_choice_payload
from skvo_veb.tests.test_column_choice import BP_EMPTY, N_ROWS, _two_band_votable
from skvo_veb.utils import lc_discovery_load
from skvo_veb.utils.curve_dash import CurveDash
from skvo_veb.utils.lc_session_cache import (
    read_serialized_lc,
    reset_lc_user_cache_for_tests,
    write_serialized_lc,
)
from volightcurve import read_lightcurve

TAB = "test-tab"
ROW = {"lc_key": "gaia-two-band", "object_name": "Gaia two band"}
PERIOD = 0.9350969


@pytest.fixture(autouse=True)
def offline_fetch(monkeypatch):
    """Every fetch returns the two-band VOTable."""
    monkeypatch.setattr(
        lc_discovery_load,
        "fetch_discovery_volightcurve",
        lambda lc_key, force_refresh=False: read_lightcurve(
            io.BytesIO(_two_band_votable()), format="votable"
        ),
    )


@pytest.fixture
def page(tmp_path, monkeypatch):
    """The Discovery page module, with the session cache in a temporary directory."""
    monkeypatch.setenv("USER_CACHE_DIR", str(tmp_path))
    reset_lc_user_cache_for_tests()
    import skvo_veb  # noqa: F401  (creates the Dash app the page registers with)
    import skvo_veb.pages.lightcurve_discovery as module

    props = {}
    monkeypatch.setattr(module, "set_props", lambda cid, value: props.setdefault(cid, value))
    module.props = props

    def trigger(component_id):
        monkeypatch.setattr(module, "ctx", SimpleNamespace(triggered_id=component_id))

    module.trigger = trigger
    yield module
    reset_lc_user_cache_for_tests()


def _load(page):
    """Builds the default curve as the Retrieve button does, and returns the store."""
    lcd, choice = lc_discovery_load.curvedash_with_choice(ROW)
    lcd.period = PERIOD
    write_serialized_lc(page.LC_DISCOVERY_PAGE_NAMESPACE, TAB, lcd.serialize())
    return {"lc_key": ROW["lc_key"], "catalog_row": ROW, "choice": column_choice_payload(choice)}


def _curve(page) -> CurveDash:
    return CurveDash.from_serialized(read_serialized_lc(page.LC_DISCOVERY_PAGE_NAMESPACE, TAB))


def test_default_columns_and_no_silent_drop():
    """G is complete: nothing dropped, nothing to say."""
    lcd, choice = lc_discovery_load.curvedash_with_choice(ROW)
    assert (choice.photometry, choice.time, choice.label) == ("g_mag", "g_obs_time", "source_id")
    assert len(lcd.lightcurve) == N_ROWS


def test_chosen_band_drops_and_counts_its_empty_rows(page):
    lcd, choice = lc_discovery_load.curvedash_with_choice(ROW, photometry="bp_mag")
    assert choice.time == "bp_obs_time"
    assert len(lcd.lightcurve) == N_ROWS - len(BP_EMPTY)
    alert = str(page._column_choice_alert(lcd, choice))
    assert f"{len(BP_EMPTY)} rows without a value in bp_obs_time were skipped." in alert


def test_show_fills_the_selects(page):
    stored = _load(page)
    outputs = page.show_lc_discovery_column_choice(stored, TAB)
    assert outputs[1] == "g_mag" and outputs[3] == "g_obs_time" and outputs[5] == "source_id"
    assert outputs[-1] == {}


def test_switch_keeps_period_and_takes_the_band_time(page):
    stored = _load(page)
    page.trigger(page._COLUMN_IDS["photometry"])
    _rev, updated, *_ = page.change_lc_discovery_columns(
        "bp_flux", "g_obs_time", "source_id", None, stored, TAB
    )
    assert updated["choice"]["time"] == "bp_obs_time"
    assert updated["choice"]["error"] == "bp_flux_error"
    lcd = _curve(page)
    assert lcd.period == PERIOD
    assert len(lcd.lightcurve) == N_ROWS - len(BP_EMPTY)


def test_no_label(page):
    stored = _load(page)
    page.trigger(page._COLUMN_IDS["label"])
    _rev, updated, *_ = page.change_lc_discovery_columns(
        "g_mag", "g_obs_time", NO_LABEL_OPTION, None, stored, TAB
    )
    assert updated["choice"]["label"] is None
    assert "label_column_name" not in _curve(page).metadata


def test_selects_showing_the_current_choice_do_nothing(page):
    stored = _load(page)
    page.trigger(page._COLUMN_IDS["photometry"])
    with pytest.raises(PreventUpdate):
        page.change_lc_discovery_columns("g_mag", "g_obs_time", "source_id", None, stored, TAB)


def test_failed_switch_puts_the_selects_back(page):
    stored = _load(page)
    page.trigger(page._COLUMN_IDS["photometry"])
    page.change_lc_discovery_columns("source_id", "g_obs_time", "source_id", None, stored, TAB)
    assert "Could not use these columns" in str(page.props["lc_discovery_plot_alert"])
    assert page.props[page._COLUMN_IDS["photometry"]] == {"value": "g_mag"}
    assert len(_curve(page).lightcurve) == N_ROWS
