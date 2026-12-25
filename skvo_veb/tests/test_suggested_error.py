"""Files that do not say which error belongs to a column: reason, suggestion, acceptance.

The layout is that of the genuine Gaia DR4 ``EPOCH_PHOTOMETRY_CCD`` file: two sets of columns in
one photcal group. The pairing rules and the suggestion are volightcurve's; the host shows them
and uses a suggested error only after the user accepts it.
"""

from __future__ import annotations

import base64
import io
import json
import re
from types import SimpleNamespace

import numpy as np
import pytest

from skvo_veb.components.column_choice import (
    N_COLUMN_CHOICE_OUTPUTS,
    column_choice_controls,
    column_choice_ids,
    column_choice_outputs,
    column_choice_payload,
    column_request,
    error_line,
)
from skvo_veb.tests.test_column_choice import N_ROWS, _read, _two_band_votable
from skvo_veb.utils import lc_discovery_load
from skvo_veb.utils.curve_dash import CurveDash
from skvo_veb.utils.lc_bridge import (
    TIME_FIRST_OF_SEVERAL,
    choose_columns,
    column_choice_message,
    export_curvedash,
    ingest_lightcurve_with_choice,
)
from skvo_veb.utils.lc_session_cache import (
    read_serialized_lc,
    reset_lc_user_cache_for_tests,
    write_serialized_lc,
)
from volightcurve import read_lightcurve

TAB = "test-tab"


def _one_group_votable() -> bytes:
    """The two-band file with both bands in one photcal group."""
    text = _two_band_votable().decode()
    bp_group = re.search(r'<GROUP name="PHOTCAL" ID="phot_sys-bp".*?</GROUP>', text, re.DOTALL).group(0)
    refs = "".join(re.findall(r'<FIELDref ref="bp_\w+"/>', bp_group))
    text = text.replace(bp_group, "")
    return text.replace('<FIELDref ref="g_flux"/>', f'{refs}<FIELDref ref="g_flux"/>').encode()


def test_the_curve_opens_without_errors_and_says_why():
    """Several errors in one group stopped the opening before."""
    lcd, choice = ingest_lightcurve_with_choice(
        io.BytesIO(_one_group_votable()), "ccd.vot", photometry="g_flux"
    )
    assert choice.error is None and choice.error_suggested == "g_flux_error"
    assert "2 flux error columns ('g_flux_error', 'bp_flux_error') in no measurement" in choice.error_missing
    assert np.isnan(lcd.lightcurve["flux_err"].to_numpy()).all()
    line = error_line(column_choice_payload(choice))
    assert line.startswith("Error column: none.")
    assert line.endswith("Suggested from the column names: g_flux_error.")


def test_ambiguous_time_takes_the_first_and_gives_the_reason():
    choice = choose_columns(_read(_one_group_votable()), photometry="bp_flux")
    assert (choice.time, choice.time_reason) == ("g_obs_time", TIME_FIRST_OF_SEVERAL)
    message = column_choice_message(choice)
    assert "'bp_flux' is the value of no measure group. The table has 2 time columns" in message
    assert "'g_obs_time' is used. Change it under Columns." in message


def test_opening_message_tells_about_the_suggestion_until_it_is_accepted():
    """The Columns section is closed at first, so the message must say it."""
    volc = _read(_one_group_votable())
    message = column_choice_message(choose_columns(volc, photometry="g_flux"))
    assert "'g_flux' is shown without errors" in message
    assert "'g_flux_error' is suggested from the column names. Accept it under Columns." in message
    accepted = choose_columns(volc, photometry="g_flux", error="g_flux_error", time="g_obs_time")
    assert column_choice_message(accepted) is None


def test_accepted_error_is_used_and_the_export_says_so():
    lcd, choice = ingest_lightcurve_with_choice(
        io.BytesIO(_one_group_votable()), "ccd.vot", photometry="bp_flux", error="bp_flux_error"
    )
    assert choice.error == "bp_flux_error" and choice.error_accepted and choice.error_suggested is None
    assert set(lcd.lightcurve["flux_err"]) == {5.0}
    assert "suggested from its name and accepted by you" in error_line(column_choice_payload(choice))
    text = " ".join(export_curvedash(lcd, "votable").decode("utf-8", errors="replace").split())
    assert "chosen by the user from the column names" in text


@pytest.mark.parametrize("error", ["bp_flux_error", "g_mag", "nothing"])
def test_only_the_suggested_error_can_be_accepted(error):
    with pytest.raises(ValueError, match="not a suggested error column"):
        choose_columns(_read(_one_group_votable()), photometry="g_flux", error=error)


def test_no_suggestion_when_the_file_answers():
    choice = choose_columns(_read(_two_band_votable()), photometry="g_flux")
    assert choice.error == "g_flux_error"
    assert choice.error_suggested is None and not choice.error_accepted


def test_button_is_shown_only_with_a_suggestion():
    volc = _read(_one_group_votable())
    outputs = column_choice_outputs(column_choice_payload(choose_columns(volc, photometry="g_flux")))
    assert len(outputs) == len(column_choice_outputs(None)) == N_COLUMN_CHOICE_OUTPUTS
    assert outputs[-1] == {} and column_choice_outputs(None)[-1] == {"display": "none"}
    answered = choose_columns(_read(_two_band_votable()), photometry="g_flux")
    assert column_choice_outputs(column_choice_payload(answered))[-1] == {"display": "none"}
    assert column_choice_ids("x")["accept_error"] in str(column_choice_controls("x"))


def test_requests_keep_the_accepted_error_until_the_photometry_changes():
    volc = _read(_one_group_votable())
    stored = column_choice_payload(choose_columns(volc, photometry="g_flux"))
    current = ("g_flux", "g_obs_time", stored["label"])
    assert column_request("accept_error", *current, stored) == (
        "g_flux", None, stored["label"], "g_flux_error",
    )
    accepted = column_choice_payload(choose_columns(volc, photometry="g_flux", error="g_flux_error"))
    assert column_request("accept_error", *current, accepted) is None
    assert column_request("time", "g_flux", "bp_obs_time", stored["label"], accepted)[3] == "g_flux_error"
    assert column_request("photometry", "bp_flux", *current[1:], accepted)[3] is None


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setenv("USER_CACHE_DIR", str(tmp_path))
    reset_lc_user_cache_for_tests()
    import skvo_veb  # noqa: F401  (creates the Dash app the pages register with)

    yield monkeypatch
    reset_lc_user_cache_for_tests()


_CONTENTS = "data:application/xml;base64," + base64.b64encode(_one_group_votable()).decode()


def test_button_on_the_processor_page(cache):
    import skvo_veb.pages.lightcurve_processor as page

    cache.setattr(page, "set_props", lambda *_args: None)

    def call(trigger, *args):
        cache.setattr(page, "ctx", SimpleNamespace(triggered_id=trigger))
        return page.upload_lightcurve(*args)

    call("lc-processor-upload-lc", _CONTENTS, None, None, None, None, "ccd.vot", TAB)
    result = call(page._COLUMN_IDS["photometry"], None, "g_flux", "g_obs_time", "source_id", None, None, TAB)
    assert result[-1] == {}
    result = call(page._COLUMN_IDS["accept_error"], None, "g_flux", "g_obs_time", "source_id", 1, None, TAB)
    assert result[-1] == {"display": "none"} and "accepted by you" in result[-2]
    lcd = CurveDash.from_serialized(read_serialized_lc(page.PAGE_NAMESPACE, TAB))
    assert set(lcd.lightcurve["flux_err"]) == {3.0}


def test_button_on_the_gp_page(cache):
    import skvo_veb.pages.gp_for_oc as page

    def call(trigger, *args):
        cache.setattr(page.dash, "ctx", SimpleNamespace(triggered_id=trigger))
        return page.upload_lc(*args)

    call("upload-lc", _CONTENTS, None, None, None, None, "ccd.vot", None, TAB)
    call(page._GP_COLUMN_IDS["photometry"], None, "g_flux", "g_obs_time", "source_id", None, None, None, TAB)
    assert json.loads(page._read_gp_transport_json(TAB))["schema"]["error"] is None
    call(page._GP_COLUMN_IDS["accept_error"], None, "g_flux", "g_obs_time", "source_id", 1, None, None, TAB)
    packet = json.loads(page._read_gp_transport_json(TAB))
    assert packet["schema"]["error"] == "g_flux_error" and len(packet["data"]) == N_ROWS


def test_button_on_the_discovery_page(cache):
    import skvo_veb.pages.lightcurve_discovery as page

    cache.setattr(
        lc_discovery_load,
        "fetch_discovery_volightcurve",
        lambda lc_key, force_refresh=False: read_lightcurve(io.BytesIO(_one_group_votable()), format="votable"),
    )
    cache.setattr(page, "set_props", lambda *_args: None)
    cache.setattr(page, "ctx", SimpleNamespace(triggered_id=page._COLUMN_IDS["accept_error"]))
    row = {"lc_key": "ccd"}
    lcd, choice = lc_discovery_load.curvedash_with_choice(row, photometry="g_flux")
    write_serialized_lc(page.LC_DISCOVERY_PAGE_NAMESPACE, TAB, lcd.serialize())
    stored = {"catalog_row": row, "choice": column_choice_payload(choice)}
    assert page.show_lc_discovery_column_choice(stored, TAB)[-2] == {}
    updated = page.change_lc_discovery_columns("g_flux", "g_obs_time", "source_id", 1, stored, TAB)[1]
    assert updated["choice"]["error"] == "g_flux_error" and updated["choice"]["error_accepted"]
    assert page.show_lc_discovery_column_choice(updated, TAB)[-2] == {"display": "none"}
