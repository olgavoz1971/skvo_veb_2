"""Tests for the Sky map window shared by Discovery and Forced photometry."""

from __future__ import annotations

from skvo_veb.utils.lc_discovery_coverage import known_target_position
from skvo_veb.utils.sky_map import UNKNOWN_POSITION_TITLE, choice_options, map_view, moc_value, window_ids


def test_footprint_and_choices_of_the_window():
    """The footprint is the declared MOC as JSON (none without one); each choice carries its dot and reason."""
    assert moc_value("North", "0/0-3") == {"name": "North", "json": {"0": [0, 1, 2, 3]}, "opacity": 0.35}
    assert moc_value("Unknown sky", None) is None
    (option,) = choice_options([("ztf", "ZTF forced photometry", "outside", "No data here.")])
    assert option["value"] == "ztf"
    assert option["label"].title == "No data here."
    assert window_ids("fp")["aladin"] == "fp_skymap_aladin"


def test_sky_map_never_resolves_a_name():
    """Coordinates are read; a name only from the last check; otherwise the map opens without a marker."""
    store = {"label": "BT Com", "ra_deg": 203.73, "dec_deg": 26.45}
    assert known_target_position("0 -60", store) == (0.0, -60.0)
    assert known_target_position("BT Com", store) == (203.73, 26.45)
    assert known_target_position("RR Lyr", store) is None
    assert map_view(None) == (UNKNOWN_POSITION_TITLE, "0 +0", [])
