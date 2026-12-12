"""The Discovery Period box shows the full period, so Recalc Phase does not round it."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from skvo_veb.utils.curve_dash import CurveDash
from skvo_veb.utils.lc_config import DOMAIN_MAG
from skvo_veb.utils.lc_session_cache import (
    read_serialized_lc,
    reset_lc_user_cache_for_tests,
    write_serialized_lc,
)

TAB = "test-tab"
PERIOD = 0.9350969  # AA And in VSX: 7 decimals


@pytest.fixture
def page(tmp_path, monkeypatch):
    """The Discovery page module, with the session cache in a temporary directory."""
    monkeypatch.setenv("USER_CACHE_DIR", str(tmp_path))
    reset_lc_user_cache_for_tests()
    import skvo_veb  # noqa: F401  (creates the Dash app the page registers with)
    import skvo_veb.pages.lightcurve_discovery as module

    monkeypatch.setattr(module, "set_props", lambda *a, **k: None)
    monkeypatch.setattr(module, "ctx", SimpleNamespace(triggered_id="lc_discovery_recalc_phase_button"))
    yield module
    reset_lc_user_cache_for_tests()


def test_restored_period_box_keeps_every_digit_through_recalc_phase(page):
    lcd = CurveDash(
        jd=np.array([2459000.5, 2459001.0, 2459001.5]),
        mag=np.array([10.0, 10.5, 10.2]),
        mag_err=np.array([0.01, 0.01, 0.01]),
        name="AA And",
        time_unit="d",
        period=PERIOD,
        epoch=2452500.73,
        active_domain=DOMAIN_MAG,
    )
    write_serialized_lc(page.LC_DISCOVERY_PAGE_NAMESPACE, TAB, lcd.serialize())

    period_box, epoch_box, _mag, _fold = page.restore_lc_discovery_curve_controls(TAB)
    assert period_box == PERIOD

    page.fold_or_recalculate_lc_discovery_phase(1, False, TAB, str(period_box), str(epoch_box))
    saved = CurveDash.from_serialized(read_serialized_lc(page.LC_DISCOVERY_PAGE_NAMESPACE, TAB))
    assert saved.period == PERIOD
