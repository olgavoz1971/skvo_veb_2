"""Tests for PhotDM ingestion in VOLightCurve (Astropy VOTable tree)."""

from __future__ import annotations

import io

import pytest
from astropy.io.votable import parse

from volightcurve import VOLightCurve
from volightcurve.lightcurve import extract_photdm
from skvo_veb.tests.volightcurve.test_time_reference import _gaia_style_votable


def test_extract_photdm_resolves_inline_params():
    """Inline photcal PARAM entries (Gaia-style) map to the phot column."""
    payload = _gaia_style_votable()
    photdms = extract_photdm(parse(io.BytesIO(payload)))
    assert "phot" in photdms
    photdm = photdms["phot"][0]  # a list since the proposed annotation (several calibrations)
    assert photdm.filter.filter_id == "GAIA/GAIA3.G"
    assert float(photdm.photcal.zp_flux.value) == pytest.approx(1.0)


def test_volightcurve_ingest_reads_photdm_for_inline_params():
    """VOLightCurve attaches Gaia-style photcal metadata from the VOTable tree."""
    volc = VOLightCurve(io.BytesIO(_gaia_style_votable()))
    photdm = volc.calibration_of("phot")
    assert photdm.filter.filter_id == "GAIA/GAIA3.G"
