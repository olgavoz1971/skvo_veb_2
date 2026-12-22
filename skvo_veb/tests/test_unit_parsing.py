"""Photometric unit text is parsed one way for conversion and for export.

``parse_unit_text`` (lc_bridge) reads the generic Astropy syntax first and falls
back to VOUnit only for text with quoted symbols such as ``'electron'.s**-1``
(VOUnits 1.1, section 2.11). Conversion refuses a unit it cannot parse; export
keeps the text as given, so the file still says what the source said.
"""

import re
import subprocess
import sys

import numpy as np
import pytest
from astropy import units as u

from skvo_veb.utils.curve_dash import CurveDash, astropy_init
from skvo_veb.utils.lc_bridge import export_curvedash, parse_unit_text
from skvo_veb.utils.lc_config import (
    DOMAIN_FLUX,
    PHOTCAL_KEY_ZP_FLUX,
    PHOTCAL_KEY_ZP_MAG,
)
from skvo_veb.utils.my_tools import PipeException

_GARBAGE = "nonsense %%"


def _flux_curve(flux_unit, photcal=None) -> CurveDash:
    return CurveDash(
        jd=np.array([2459000.1, 2459000.2]),
        flux=np.array([1000.0, 1010.0]),
        flux_err=np.array([1.0, 1.0]),
        name="unit_test",
        time_unit="d",
        timescale="tdb",
        flux_unit=flux_unit,
        active_domain=DOMAIN_FLUX,
        photcal=photcal,
    )


@pytest.mark.parametrize("text", [None, ""])
def test_absent_unit_is_dimensionless(text):
    assert parse_unit_text(text) is None
    assert astropy_init(text) == u.dimensionless_unscaled


@pytest.mark.parametrize(
    "text, expected",
    [
        ("count/s", u.count / u.s),
        ("electron s-1", u.electron / u.s),
        ("mJy", u.mJy),
    ],
)
def test_known_spellings_parse(text, expected):
    unit = astropy_init(text)
    assert unit.is_equivalent(expected)
    assert (1 * unit).to_value(expected) == pytest.approx(1.0)


_QUOTED_ELECTRON = """
import astropy.units as u
from skvo_veb.utils.curve_dash import astropy_init
unit = astropy_init("'electron'.s**-1")
assert unit.is_equivalent(u.electron / u.s), unit
assert (1 * unit).to_value(astropy_init("'electron'.s**-1")) == 1.0
print("ok")
"""


def test_quoted_electron_parses_in_a_fresh_process():
    """The quoted ``'electron'`` of Gaia DR4 parses through the VOUnit fallback.

    Run in a fresh process: an unquoted ``electron`` read earlier in the same
    process (another test's fixture) makes Astropy refuse the quoted one
    (volightcurve docs/known_issues.md, issue 5). The quoted unit is a VOUnit
    custom unit, so it is compared only with the same spelling (column and
    zero point of one file must match).
    """
    result = subprocess.run(
        [sys.executable, "-c", _QUOTED_ELECTRON], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().endswith("ok")


def test_garbage_unit_raises():
    with pytest.raises(ValueError):
        parse_unit_text(_GARBAGE)
    with pytest.raises(PipeException, match="Calibration section"):
        astropy_init(_GARBAGE)


def test_conversion_refuses_garbage_flux_unit():
    """A dimensionless zero point must not silently accept an unparsable flux unit."""
    lcd = _flux_curve(_GARBAGE, photcal={PHOTCAL_KEY_ZP_FLUX: 1.0, PHOTCAL_KEY_ZP_MAG: 25.0})
    with pytest.raises(PipeException):
        lcd.convert_to_mag()


def test_export_keeps_unparsable_unit_text():
    from skvo_veb.utils.lc_config import PHOTCAL_KEY_FILTER_NAME

    # a VOTable needs a passband (decision D); a name is enough
    votable = export_curvedash(_flux_curve(_GARBAGE, photcal={PHOTCAL_KEY_FILTER_NAME: "test band"}), "votable").decode()
    flux_field = re.search(r'<FIELD[^>]*name="flux"[^>]*>', votable)
    assert flux_field is not None
    assert f'unit="{_GARBAGE}"' in flux_field.group(0)
