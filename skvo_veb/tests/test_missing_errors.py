"""A missing uncertainty is NaN, never 0.0, and export leaves an empty error column out."""

from __future__ import annotations

import io

import numpy as np
import pytest

from skvo_veb.utils.curve_dash import CurveDash
from skvo_veb.utils.lc_bridge import export_curvedash, ingest_lightcurve_with_choice
from skvo_veb.utils.lc_config import DOMAIN_FLUX, DOMAIN_MAG, EXPORT_FORMATS

JD = np.array([2459000.5, 2459001.0, 2459001.5])
EXTENSION = {
    "votable_binary": "vot",
    "votable_text": "vot",
    "ascii.ecsv": "ecsv",
    "ascii.commented_header": "dat",
    "csv": "csv",
}
DAT_WITHOUT_ERRORS = "# JD0=2400000\n# FILTER=V\n# mag0=10\n# jd mag\n59000.0 12.1\n59000.5 12.2\n59001.0 12.3\n"


def test_upload_without_error_column_gives_nan_errors():
    lcd, choice = ingest_lightcurve_with_choice(io.BytesIO(DAT_WITHOUT_ERRORS.encode()), "v.dat")
    assert choice.error is None
    assert np.isnan(lcd.lightcurve["mag_err"].to_numpy(dtype=float)).all()


@pytest.mark.parametrize("mag_err", [None, [0.0, -0.01, 0.0]])
def test_magnitude_without_a_real_error_is_nan(mag_err):
    """No error, or an error of zero or less, is NaN, as for flux."""
    lcd = CurveDash(jd=JD, mag=[12.0, 12.1, 12.2], mag_err=mag_err, active_domain=DOMAIN_MAG)
    assert np.isnan(lcd.lightcurve["mag_err"].to_numpy(dtype=float)).all()


def test_flux_without_error_is_nan():
    lcd = CurveDash(jd=JD, flux=[100.0, 101.0, 102.0], active_domain=DOMAIN_FLUX)
    assert np.isnan(lcd.lightcurve["flux_err"].to_numpy(dtype=float)).all()


def test_real_magnitude_errors_are_kept():
    lcd = CurveDash(jd=JD, mag=[12.0, 12.1, 12.2], mag_err=[0.01, 0.02, 0.03], active_domain=DOMAIN_MAG)
    assert np.allclose(lcd.lightcurve["mag_err"].to_numpy(dtype=float), [0.01, 0.02, 0.03])


@pytest.mark.parametrize("fmt", EXPORT_FORMATS)
def test_export_leaves_out_an_error_column_with_no_value(fmt):
    """The exported file has no error column; read back, it still has no uncertainty."""
    lcd, _ = ingest_lightcurve_with_choice(io.BytesIO(DAT_WITHOUT_ERRORS.encode()), "v.dat")
    payload = export_curvedash(lcd, fmt)
    assert b"mag_err" not in payload and b"flux_error" not in payload
    back, choice = ingest_lightcurve_with_choice(io.BytesIO(payload), f"back.{EXTENSION[fmt]}")
    assert choice.error is None
    assert len(back.lightcurve) == 3
    assert np.isnan(back.lightcurve["mag_err"].to_numpy(dtype=float)).all()


@pytest.mark.parametrize("fmt", ["votable_text", "ascii.ecsv", "csv"])
def test_export_keeps_an_error_column_with_some_values(fmt):
    from skvo_veb.utils.lc_config import PHOTCAL_KEY_FILTER_NAME

    lcd = CurveDash(
        jd=JD, mag=[12.0, 12.1, 12.2], mag_err=[0.01, np.nan, 0.03], active_domain=DOMAIN_MAG,
        photcal={PHOTCAL_KEY_FILTER_NAME: "V"},  # a VOTable needs a passband (decision D)
    )
    assert b"mag_err" in export_curvedash(lcd, fmt)
