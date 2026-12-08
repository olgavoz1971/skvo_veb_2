"""TESS exports label electrons per second as count/s, never as an unquoted electron.

An unquoted ``electron`` read in a process makes Astropy reject the quoted
``'electron'`` of Gaia DR4 files for the rest of that process (volightcurve
docs/known_issues.md, issue 5). The check reads the export in a fresh process,
as the server would on upload.
"""

import re
import subprocess
import sys

import numpy as np
from astropy import units as u

from skvo_veb.utils.curve_dash import CurveDash
from skvo_veb.utils.lc_bridge import export_curvedash
from skvo_veb.utils.lc_config import DOMAIN_FLUX
from skvo_veb.utils.mission_config.tess import (
    archive_flux_unit_for_pipeline,
    electron_rate_as_count_rate,
    resolve_photcal,
)

_READ_THEN_GAIA_UNIT = """
import sys, logging
logging.disable(logging.CRITICAL)
import astropy.units as u
from volightcurve.lightcurve import VOLightCurve
volc = VOLightCurve(sys.argv[1], strict=True)
assert volc.calibration_problems() == {}, volc.calibration_problems()
u.Unit("'electron'.s**-1", format="vounit")  # Gaia DR4 spelling; raises after an unquoted electron
print("ok")
"""


def _spoc_export() -> bytes:
    lcd = CurveDash(
        jd=np.array([2459000.1, 2459000.2]),
        flux=np.array([1000.0, 1010.0]),
        flux_err=np.array([1.0, 1.0]),
        name="TIC 455790537",
        time_unit="d",
        timescale="tdb",
        flux_unit=archive_flux_unit_for_pipeline(["SPOC"], u.electron / u.s),
        active_domain=DOMAIN_FLUX,
        photcal=resolve_photcal(["SPOC"], tess_mag=10.0),
    )
    return export_curvedash(lcd, "votable")


def test_electron_rate_is_labelled_count_rate():
    assert electron_rate_as_count_rate(u.electron / u.s) == "count/s"
    assert electron_rate_as_count_rate("electron / s") == "count/s"
    assert electron_rate_as_count_rate(u.Jy) is None
    assert electron_rate_as_count_rate(u.dimensionless_unscaled) is None
    assert electron_rate_as_count_rate("not a unit %%") is None


def test_spoc_export_has_no_unquoted_electron():
    units = re.findall(r'unit="([^"]*)"', _spoc_export().decode())
    assert not any("electron" in unit for unit in units), units


def test_reading_an_export_leaves_gaia_electron_parsable(tmp_path):
    path = tmp_path / "tess_spoc.vot"
    path.write_bytes(_spoc_export())
    run = subprocess.run(
        [sys.executable, "-W", "ignore", "-c", _READ_THEN_GAIA_UNIT, str(path)],
        capture_output=True, text=True, check=False,
    )
    assert run.returncode == 0, run.stderr[-2000:]
    assert run.stdout.strip().endswith("ok")
