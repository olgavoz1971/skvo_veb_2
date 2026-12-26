"""Tests for the Sky map window shared by Discovery and Forced photometry."""

from __future__ import annotations

from skvo_veb.utils.sky_map import choice_options, moc_value, window_ids


def test_footprint_and_choices_of_the_window():
    """The footprint is the declared MOC as JSON (none without one); each choice carries its dot and reason."""
    assert moc_value("North", "0/0-3") == {"name": "North", "json": {"0": [0, 1, 2, 3]}, "opacity": 0.35}
    assert moc_value("Unknown sky", None) is None
    (option,) = choice_options([("ztf", "ZTF forced photometry", "outside", "No data here.")])
    assert option["value"] == "ztf"
    assert option["label"].title == "No data here."
    assert window_ids("fp")["aladin"] == "fp_skymap_aladin"
