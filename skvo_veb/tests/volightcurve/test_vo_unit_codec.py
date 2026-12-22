"""Tests for the shared VO unit codec (internal None ↔ wire empty string)."""

from __future__ import annotations

from astropy import units as u

from volightcurve.vo_unit_codec import (
    VO_DIMENSIONLESS_WIRE,
    rewrite_astropy_empty_unit_attributes,
    to_display,
    to_internal,
    to_wire,
)


def test_codec_maps_empty_and_astropy_sentinel_to_none():
    """Empty wire tokens and Astropy ``---`` become internal ``None``."""
    assert to_internal(None) is None
    assert to_internal("") is None
    assert to_internal("---") is None
    assert to_internal(u.dimensionless_unscaled) is None
    assert to_internal("Jy") == "Jy"


def test_codec_wire_and_display_never_expose_none():
    """Wire and UI helpers never return ``None`` for unitless values."""
    assert to_wire(None) == VO_DIMENSIONLESS_WIRE
    assert to_wire("") == VO_DIMENSIONLESS_WIRE
    assert to_display(None) == "dimensionless"
    assert to_display("---") == "dimensionless"
    assert to_display("Jy") == "Jy"


def test_rewrite_astropy_empty_unit_attributes():
    """Post-processing replaces Astropy ``unit=\"---\"`` with the wire token."""
    raw = b'<PARAM name="zeroPointFlux" unit="---" value="1"/>'
    fixed = rewrite_astropy_empty_unit_attributes(raw)
    expected = f'unit="{VO_DIMENSIONLESS_WIRE}"'.encode("ascii")
    assert expected in fixed
    assert b'unit="---"' not in fixed
