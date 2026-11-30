"""Tests for the NAME_RESOLVER switch and the VSX resolver."""

from unittest.mock import patch

import pytest
import requests
from lc_discovery.vsx import VsxNotResolvedError, VsxObject

from skvo_veb.config import Config
from skvo_veb.utils.my_tools import PipeException
from skvo_veb.utils.name_resolver import get_name_resolver
from skvo_veb.utils.simbad_resolver import resolve_simbad_name
from skvo_veb.utils.vsx_resolver import resolve_vsx_name


def _star() -> VsxObject:
    """Builds a VSX record for the tests."""
    return VsxObject(
        name="V* TEST", oid="1", auid=None, ra_deg=10.0, dec_deg=-5.0,
        variability_type=None, period_days=None, epoch_jd=None, max_mag=None,
        min_mag=None, spectral_type=None, constellation=None, detail_url="u",
    )


def test_default_resolver_is_simbad(monkeypatch):
    """An unset variable keeps Simbad."""
    monkeypatch.delenv("NAME_RESOLVER", raising=False)
    assert get_name_resolver() == (resolve_simbad_name, "Simbad")


def test_vsx_resolver_is_selected(monkeypatch):
    """The vsx key selects the VSX resolver."""
    monkeypatch.setenv("NAME_RESOLVER", "VSX")
    assert get_name_resolver() == (resolve_vsx_name, "VSX")


def test_unknown_resolver_fails_immediately(monkeypatch):
    """A value outside the two keys is an explicit error."""
    monkeypatch.setenv("NAME_RESOLVER", "gaia")
    with pytest.raises(ValueError, match="'gaia'"):
        Config.name_resolver()


def test_vsx_result_has_position_and_no_identifiers():
    """The VSX answer is mapped to the shared payload."""
    with patch("skvo_veb.utils.vsx_resolver.resolve_vsx", return_value=_star()):
        result = resolve_vsx_name(" x ")
    assert (result.query_name, result.main_id, result.identifiers) == ("x", "V* TEST", ())
    assert (result.ra_deg, result.dec_deg) == (10.0, -5.0)


def test_vsx_errors_become_pipe_exceptions():
    """Unknown, unreachable and unreadable answers are reported, not hidden."""
    cases = [
        (VsxNotResolvedError("x"), "not found in VSX"),
        (requests.ConnectionError("down"), "Cannot reach VSX"),
        (ValueError("bad xml"), "could not be read"),
    ]
    for error, text in cases:
        with patch("skvo_veb.utils.vsx_resolver.resolve_vsx", side_effect=error):
            with pytest.raises(PipeException, match=text):
                resolve_vsx_name("x")
