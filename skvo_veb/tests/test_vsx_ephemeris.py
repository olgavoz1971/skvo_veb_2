"""Tests of the on-demand VSX period and epoch (offline: VSX lookups are replaced).

The AA And values are those VSX gave on 2026-12-12 (``view=api.object&ident=AA And``):
RA2000 346.34517, Dec 47.67631, Period 0.9350969, Epoch 2452500.73, type EB, OID 55.
"""

from __future__ import annotations

import numpy as np
import pytest
import requests
from lc_discovery.vsx import VsxConeMatch, VsxNotResolvedError, VsxObject

from skvo_veb.utils.curve_dash import CurveDash
from skvo_veb.utils.lc_config import DEFAULT_EPOCH_JD, DOMAIN_MAG
from skvo_veb.utils.my_tools import PipeException
from skvo_veb.utils.vsx_ephemeris import (
    METADATA_KEY_EPHEMERIS_SOURCE,
    apply_vsx_ephemeris,
    find_vsx_star,
    forget_vsx_source_if_changed,
    vsx_ephemeris_message,
)

RA, DEC = 346.34517, 47.67631


def _star(name="AA And", ra=RA, dec=DEC, period=0.9350969, epoch=2452500.73, oid="55"):
    return VsxObject(
        name=name, oid=oid, auid=None, ra_deg=ra, dec_deg=dec, variability_type="EB",
        period_days=period, epoch_jd=epoch, max_mag=None, min_mag=None, spectral_type=None,
        constellation=None, detail_url=f"https://vsx.aavso.org/index.php?view=detail.top&oid={oid}",
    )


def _unknown(name):
    raise VsxNotResolvedError(name)


def _no_cone(*args):
    raise AssertionError("position search not expected")


def _curve(period=None, epoch=None):
    return CurveDash(
        jd=np.array([2459000.5, 2459001.0, 2459001.5]),
        mag=np.array([10.0, 10.5, 10.2]),
        mag_err=np.array([0.01, 0.01, 0.01]),
        name="AA And",
        time_unit="d",
        timescale="tcb",
        period=period,
        epoch=epoch,
        active_domain=DOMAIN_MAG,
    )


def test_name_match_near_the_position_is_used():
    match = find_vsx_star("AA And", RA, DEC + 1 / 3600, resolve=lambda n: _star(), cone=_no_cone)
    assert match.found_by == "name"
    assert match.separation_arcsec == pytest.approx(1.0, abs=1e-6)


def test_name_far_from_the_position_falls_back_to_the_cone():
    other = _star("Other", dec=DEC + 1)
    calls = []

    def cone(ra, dec, radius):
        calls.append(radius)
        return [VsxConeMatch(_star(), 0.5)]

    match = find_vsx_star("AA And", RA, DEC, resolve=lambda n: other, cone=cone)
    assert match.found_by == "position" and match.star.name == "AA And"
    assert calls == [10.0]
    assert "not used" in match.notes[0]


def test_unknown_name_uses_the_cone():
    match = find_vsx_star(
        "TIC 1", RA, DEC, resolve=_unknown, cone=lambda *a: [VsxConeMatch(_star(), 0.2)]
    )
    assert match.found_by == "position"
    assert "does not know the name" in match.notes[0]


def test_several_stars_in_the_cone_are_refused():
    cone = lambda *a: [VsxConeMatch(_star("A"), 1.0), VsxConeMatch(_star("B"), 4.0)]  # noqa: E731
    with pytest.raises(PipeException, match="Several VSX stars.*A \\(1.0″\\), B \\(4.0″\\)"):
        find_vsx_star(None, RA, DEC, resolve=_unknown, cone=cone)


def test_no_star_and_no_position_are_reported():
    with pytest.raises(PipeException, match="No VSX star within 10″"):
        find_vsx_star("x", RA, DEC, resolve=_unknown, cone=lambda *a: [])
    with pytest.raises(PipeException, match="no position"):
        find_vsx_star("x", None, None, resolve=_unknown, cone=_no_cone)


def test_name_without_position_is_used_and_said_so():
    match = find_vsx_star("AA And", None, None, resolve=lambda n: _star(), cone=_no_cone)
    assert match.separation_arcsec is None
    assert "not checked" in match.notes[0]


def test_network_failure_is_a_message():
    def down(name):
        raise requests.ConnectionError("refused")

    with pytest.raises(PipeException, match="VSX did not answer"):
        find_vsx_star("AA And", RA, DEC, resolve=down, cone=_no_cone)


def test_apply_replaces_period_and_epoch_and_records_the_source():
    lcd = _curve(period=1.5, epoch=2450000.0)
    match = find_vsx_star("AA And", RA, DEC, resolve=lambda n: _star(), cone=_no_cone)
    applied = apply_vsx_ephemeris(lcd, match)
    assert lcd.period == 0.9350969 and lcd.period_unit == "d"
    assert lcd.epoch == 2452500.73
    assert (applied["old_period"], applied["old_epoch"]) == (1.5, 2450000.0)
    source = lcd.metadata[METADATA_KEY_EPHEMERIS_SOURCE]
    assert source["vsx_oid"] == "55" and source["epoch_jd"] == 2452500.73
    phase = ((lcd.jd - 2452500.73) / 0.9350969) % 1
    assert np.allclose(lcd.lightcurve["phase"], phase)
    restored = CurveDash.from_serialized(lcd.serialize())
    assert restored.metadata[METADATA_KEY_EPHEMERIS_SOURCE]["vsx_name"] == "AA And"


def test_apply_keeps_what_vsx_does_not_give():
    lcd = _curve(period=None, epoch=2450000.0)
    applied = apply_vsx_ephemeris(lcd, find_vsx_star(
        "X", None, None, resolve=lambda n: _star(epoch=None), cone=_no_cone))
    assert lcd.period == 0.9350969 and lcd.epoch == 2450000.0
    assert applied["epoch"] is None and applied["old_period"] is None


def test_apply_refuses_a_star_without_period_and_epoch():
    lcd = _curve()
    with pytest.raises(PipeException, match="no period and no epoch"):
        apply_vsx_ephemeris(lcd, find_vsx_star(
            "X", None, None, resolve=lambda n: _star(period=None, epoch=None), cone=_no_cone))
    assert lcd.period is None and lcd.epoch == DEFAULT_EPOCH_JD


def test_message_states_the_time_system_and_what_was_replaced():
    lcd = _curve(period=1.5)
    match = find_vsx_star("AA And", RA, DEC, resolve=lambda n: _star(), cone=_no_cone)
    text = vsx_ephemeris_message(match, apply_vsx_ephemeris(lcd, match), "TCB, BARYCENTER")
    assert "VSX AA And (OID 55, EB; found by name, 0.0″" in text
    assert "Period 0.9350969 d." in text
    assert "not converted to this light curve's time system (TCB, BARYCENTER)" in text
    assert "Replaced period 1.5 d." in text
    assert "epoch JD" not in text.split("Replaced")[1]


def test_hand_edited_values_drop_the_vsx_source():
    lcd = _curve()
    apply_vsx_ephemeris(lcd, find_vsx_star("X", None, None, resolve=lambda n: _star(), cone=_no_cone))
    forget_vsx_source_if_changed(lcd)
    assert METADATA_KEY_EPHEMERIS_SOURCE in lcd.metadata
    lcd.period = 0.93510
    forget_vsx_source_if_changed(lcd)
    assert METADATA_KEY_EPHEMERIS_SOURCE not in lcd.metadata
