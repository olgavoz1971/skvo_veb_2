"""Tests for ``.dat`` comment-line metadata (JD0, FILTER, column header)."""

from __future__ import annotations

import io
import json

import pytest

from skvo_veb.utils.lc_bridge import (
    ingest_lightcurve_file,
    ingest_volightcurve_file,
    pack_volc_to_json,
)
from skvo_veb.utils.lc_config import (
    PHOTCAL_KEY_FILTER_IDENTIFIER,
    PHOTCAL_KEY_FILTER_NAME,
    PHOTCAL_KEY_ZP_FLUX,
    PHOTCAL_KEY_ZP_MAG,
)


def _sample_dat() -> bytes:
    return b"""# JD0 = 2400000.5
# FILTER = Gaia/GAIA3.G
# jd mag mag_err
52500.1 12.3 0.01
52501.2 12.4 0.01
"""


def test_dat_upload_reads_filter_from_comment_line():
    """FILTER= in a ``#`` comment is applied to photcal on GP/bridge upload."""
    volc = ingest_volightcurve_file(io.BytesIO(_sample_dat()), "curve.dat")
    assert volc.table.colnames[:3] == ["jd", "mag", "mag_err"]
    assert volc.timesys.timeorigin == 2400000.5
    assert volc.table.meta.get("filter") == "Gaia/GAIA3.G"

    packet = json.loads(pack_volc_to_json(volc))
    photcal = packet["meta"]["photcal"]
    assert photcal[PHOTCAL_KEY_FILTER_IDENTIFIER] == "Gaia/GAIA3.G"
    assert photcal[PHOTCAL_KEY_FILTER_NAME] == "Gaia/GAIA3.G"


def test_dat_epoch_stored_absolute_jd_mjd_ui_offset():
    """Ingest uses file JD0; UI epoch field uses MJD (``DEFAULT_EPOCH_JD``), same as time axis."""
    from skvo_veb.utils.lc_bridge import volc_to_curvedash
    from skvo_veb.utils.lc_config import DEFAULT_EPOCH_JD, display_epoch_offset

    dat = b"""# JD0=2400000
# EPOCH=58738.0
# jd phot flux_error
58738.68 1.0 0.1
"""
    volc = ingest_volightcurve_file(io.BytesIO(dat), "e.dat")
    lcd = volc_to_curvedash(volc, "e.dat")
    assert lcd.epoch == pytest.approx(58738.0 + 2400000.0)
    assert display_epoch_offset(lcd.epoch, DEFAULT_EPOCH_JD) == pytest.approx(58737.5)


def test_dat_upload_tess_votable_export_includes_filter_identifier():
    """A bare ``FILTER=VV`` in a ``.dat`` is a filter name, not a service identifier.

    The identifier stays empty (it needs a ``Facility/Subcategory.Band`` code); the
    name is written to the TESS-profile VOTable as ``filterName``.
    """
    from skvo_veb.utils.lc_bridge import export_curvedash
    from skvo_veb.utils.lc_config import VOTABLE_FORMAT_BINARY

    dat = b"""# JD0=2400000
# FILTER=VV
# jd phot flux_error
58738.68 6752.18 3.18
58738.70 6004.79 3.09
"""
    lcd = ingest_lightcurve_file(io.BytesIO(dat), "user.dat")
    assert not lcd.metadata["photcal"].get(PHOTCAL_KEY_FILTER_IDENTIFIER)
    assert lcd.metadata["photcal"][PHOTCAL_KEY_FILTER_NAME] == "VV"

    payload = export_curvedash(lcd, VOTABLE_FORMAT_BINARY, profile="tess")
    assert b"VV" in payload
    assert b"filterName" in payload
    assert b"filterIdentifier" not in payload


def test_dat_votable_export_without_table_description():
    """ASCII ``.dat`` VOTable export proceeds when DESCRIPTION metadata is absent."""
    from skvo_veb.utils.lc_bridge import export_curvedash
    from skvo_veb.utils.lc_config import VOTABLE_FORMAT_BINARY

    dat = b"""# filter=V
# JD0=2400000
# jd mag mag_err label
# mag0=20.0
60821.47960 12.980 0.050 AA
60822.38899 10.757 0.004 IN
"""
    lcd = ingest_lightcurve_file(io.BytesIO(dat), "V_sorted.dat")
    payload = export_curvedash(lcd, VOTABLE_FORMAT_BINARY)
    assert b"filterName" in payload
    assert b"filterIdentifier" not in payload


def test_votable_export_without_any_passband_is_refused_with_the_reason():
    """Decision D of the proposed annotation: no photometry without its passband. A
    ``.dat`` without a filter is read, but its VOTable export is refused, and the
    message says what is missing. (Before: written without ``filterIdentifier``; a
    filter name alone still gives no identifier, see the test above.)"""
    from skvo_veb.utils.lc_bridge import export_curvedash
    from skvo_veb.utils.lc_config import VOTABLE_FORMAT_BINARY
    from skvo_veb.utils.my_tools import PipeException

    dat = b"""# JD0=2400000
# jd mag mag_err
60821.47960 12.980 0.050
"""
    lcd = ingest_lightcurve_file(io.BytesIO(dat), "no_filter.dat")
    with pytest.raises(PipeException, match="passband"):
        export_curvedash(lcd, VOTABLE_FORMAT_BINARY)


def test_votable_export_keeps_label_column_name():
    """A non-standard label column keeps its name and UCD on VOTable export."""
    from skvo_veb.utils.lc_bridge import export_curvedash
    from skvo_veb.utils.lc_config import VOTABLE_FORMAT_BINARY
    from volightcurve import VOLightCurve

    dat = b"""# JD0 = 2400000.5
# FILTER = R
# jd mag mag_err authorrr
58000.1 12.1 0.01 SHU
58000.2 12.2 0.02 SKV
"""
    lcd = ingest_lightcurve_file(io.BytesIO(dat), "R.dat")
    assert lcd.metadata.get("label_column_name") == "authorrr"
    payload = export_curvedash(lcd, VOTABLE_FORMAT_BINARY)
    restored = VOLightCurve(io.BytesIO(payload))
    assert "authorrr" in restored.table.colnames
    assert "label" not in restored.table.colnames
    assert restored.table["authorrr"].info.meta["ucd"] == "meta.id"


def test_all_nan_magnitude_yields_to_finite_flux():
    """Host series selection uses flux when magnitude is entirely NaN."""
    import numpy as np
    from astropy.table import Table
    from volightcurve import VOLightCurve
    from skvo_veb.utils.lc_bridge import _resolve_photometry_column

    table = Table()
    table["jd"] = [2459000.0, 2459001.0]
    table["mag"] = [np.nan, np.nan]
    table["flux"] = [1.0, 2.0]
    volc = VOLightCurve.from_table(table)
    assert _resolve_photometry_column(volc) == "flux"


def test_dat_mag0_reaches_curvedash_photcal():
    """``# MAG0=`` on a ``.dat`` file must survive ``ingest_lightcurve_file``."""
    dat = b"""# JD0=2400000
# MAG0=10.0
# jd mag mag_err
59853.35869 0.112 0.003
59853.36101 0.052 0.002
"""
    lcd = ingest_lightcurve_file(io.BytesIO(dat), "curve.dat")
    photcal = lcd.metadata.get("photcal") or {}
    assert photcal.get(PHOTCAL_KEY_ZP_MAG) == pytest.approx(10.0)
    assert PHOTCAL_KEY_ZP_FLUX not in photcal
