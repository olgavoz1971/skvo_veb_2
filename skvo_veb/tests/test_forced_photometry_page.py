"""Tests for the Forced photometry page: the login rule."""

from __future__ import annotations

from lc_discovery.forced_photometry import list_services

from skvo_veb.utils.forced_photometry_page import (
    coverage_lines,
    coverage_position,
    credentials_from_form,
    missing_login,
)


def test_login_from_form_is_always_a_mapping(monkeypatch):
    """An empty form gives ``{}``, never ``None``: lc_discovery then never uses the login of the server."""
    monkeypatch.setenv("ATLAS_TOKEN", "server-token")
    atlas = next(service for service in list_services() if service.service_id == "atlas")
    assert credentials_from_form(atlas, {"token": "  "}) == {}
    assert missing_login(atlas, {}) == ["ATLAS token"]
    assert credentials_from_form(atlas, {"token": " abc ", "other": "x"}) == {"token": "abc"}


def test_coverage_checks_the_typed_position():
    """The typed position is checked, not the chosen star: Dec -60 is outside the sky of ZTF only."""
    chosen = {"ra": 203.73, "dec": 26.45}
    ra_deg, dec_deg = coverage_position("position", "0 -60", chosen)
    assert (ra_deg, dec_deg) == (0.0, -60.0)
    status = {name: state for name, state, _ in coverage_lines(ra_deg, dec_deg, None, None)}
    assert status == {"ATLAS forced photometry": "inside", "ZTF forced photometry": "outside"}
    early = {name: state for name, state, _ in coverage_lines(ra_deg, dec_deg, 50000.0, 50100.0)}
    assert set(early.values()) == {"outside"}
    assert coverage_position("dr4", "123", chosen) == (203.73, 26.45)
