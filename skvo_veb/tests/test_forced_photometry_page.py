"""Tests for the Forced photometry page: the login rule."""

from __future__ import annotations

from lc_discovery.forced_photometry import list_services

from skvo_veb.utils.forced_photometry_page import credentials_from_form, missing_login


def test_login_from_form_is_always_a_mapping(monkeypatch):
    """An empty form gives ``{}``, never ``None``: lc_discovery then never uses the login of the server."""
    monkeypatch.setenv("ATLAS_TOKEN", "server-token")
    atlas = next(service for service in list_services() if service.service_id == "atlas")
    assert credentials_from_form(atlas, {"token": "  "}) == {}
    assert missing_login(atlas, {}) == ["ATLAS token"]
    assert credentials_from_form(atlas, {"token": " abc ", "other": "x"}) == {"token": "abc"}
