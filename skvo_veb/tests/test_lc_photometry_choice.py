"""Tests for the choice of the photometry column in Discovery light curves."""

from __future__ import annotations

import io

import numpy as np
import pytest

from skvo_veb.utils.lc_bridge import (
    choose_columns,
    export_curvedash,
    list_photometry_candidates,
    volc_to_curvedash,
)
from skvo_veb.components.column_choice import photometry_options as photometry_select_options
from volightcurve import VOLightCurve

_VOTABLE = """<?xml version="1.0" encoding="UTF-8"?>
<VOTABLE version="1.4" xmlns="http://www.ivoa.net/xml/VOTable/v1.3">
<RESOURCE type="results">
<TIMESYS ID="ts" refposition="BARYCENTER" timeorigin="2457000" timescale="TDB"/>
<GROUP name="photcal" ID="photcal_sap_flux">
 <PARAM name="filter" datatype="char" arraysize="*" value="TESS" utype="photDM:PhotometryFilter.name"/>
</GROUP>
<GROUP name="photcal" ID="photcal_pdcsap_flux">
 <PARAM name="filter" datatype="char" arraysize="*" value="TESS" utype="photDM:PhotometryFilter.name"/>
</GROUP>
<TABLE>
<DESCRIPTION>All registered flux and background columns are issued.</DESCRIPTION>
<FIELD name="time" datatype="double" unit="d" ucd="time.epoch" ref="ts"/>
<FIELD name="pdcsap_flux" datatype="double" unit="count/s" ucd="phot.flux" ref="photcal_pdcsap_flux"/>
<FIELD name="pdcsap_flux_err" datatype="double" unit="count/s" ucd="stat.error;phot.flux" ref="photcal_pdcsap_flux"/>
<FIELD name="sap_flux" datatype="double" unit="count/s" ucd="phot.flux" ref="photcal_sap_flux"/>
<FIELD name="sap_flux_err" datatype="double" unit="count/s" ucd="stat.error;phot.flux" ref="photcal_sap_flux"/>
<FIELD name="sap_bkg" datatype="double" unit="count/s" ucd="instr.background"/>
<DATA><TABLEDATA>
<TR><TD>1.0</TD><TD>100.0</TD><TD>1.0</TD><TD>200.0</TD><TD>2.0</TD><TD>5.0</TD></TR>
<TR><TD>1.1</TD><TD>101.0</TD><TD>1.1</TD><TD>201.0</TD><TD>2.1</TD><TD>5.0</TD></TR>
<TR><TD>1.2</TD><TD>102.0</TD><TD>1.2</TD><TD>202.0</TD><TD>2.2</TD><TD>5.0</TD></TR>
</TABLEDATA></DATA>
</TABLE>
</RESOURCE>
</VOTABLE>
"""


@pytest.fixture
def volc() -> VOLightCurve:
    """Multi-column TESS-style light curve with one photcal group per flux."""
    return VOLightCurve(io.BytesIO(_VOTABLE.encode()))


def test_candidates_list_flux_columns_without_background(volc):
    """Both flux columns are offered; the background column is not."""
    candidates = list_photometry_candidates(volc)
    assert [c["column"] for c in candidates] == ["pdcsap_flux", "sap_flux"]
    assert all(c["domain"] == "flux" for c in candidates)
    assert [c["default"] for c in candidates] == [True, False]
    assert candidates[0]["filter"] == "TESS"


def test_error_column_follows_photcal_reference(volc):
    """Each flux column gets the error column with the same photcal group."""
    assert choose_columns(volc, photometry="pdcsap_flux").error == "pdcsap_flux_err"
    assert choose_columns(volc, photometry="sap_flux").error == "sap_flux_err"


def test_curvedash_default_column_is_unchanged(volc):
    """Without a choice the default column and its errors are used."""
    lcd = volc_to_curvedash(volc, "tess.vot")
    assert np.allclose(lcd.lightcurve["flux"].to_numpy(), [100.0, 101.0, 102.0])
    assert np.allclose(lcd.lightcurve["flux_err"].to_numpy(), [1.0, 1.1, 1.2])


def test_curvedash_chosen_column_takes_its_own_errors(volc):
    """Choosing ``sap_flux`` switches the values and the paired errors together."""
    lcd = volc_to_curvedash(volc, "tess.vot", primary_col="sap_flux")
    assert np.allclose(lcd.lightcurve["flux"].to_numpy(), [200.0, 201.0, 202.0])
    assert np.allclose(lcd.lightcurve["flux_err"].to_numpy(), [2.0, 2.1, 2.2])


def test_curvedash_rejects_non_photometry_column(volc):
    """A background column is not a valid choice."""
    with pytest.raises(ValueError, match="not a photometry column"):
        volc_to_curvedash(volc, "tess.vot", primary_col="sap_bkg")


def test_select_options_label_has_unit_and_filter(volc):
    """The dropdown label shows column, unit and filter."""
    options = photometry_select_options(list_photometry_candidates(volc))
    assert options[0]["value"] == "pdcsap_flux"
    assert options[0]["label"].startswith("pdcsap_flux (")
    assert "TESS" in options[0]["label"]


def test_export_description_keeps_the_source_text_and_ends_with_the_note(volc):
    """The source description comes first, unchanged; the processing note is last."""
    from skvo_veb.utils.lc_bridge import _curvedash_to_export_volc

    lcd = volc_to_curvedash(volc, "tess.vot", primary_col="sap_flux")
    envelope = _curvedash_to_export_volc(lcd).table.meta["vo_envelope"]  # the export path
    text = envelope["table_description"]
    assert text.startswith("All registered flux and background columns")
    note = text[text.index("Processing note:"):]
    assert note.startswith("Processing note: this file holds one photometry series: column 'sap_flux'")
    assert "uncertainty from column 'sap_flux_err'" in note
    # sap_bkg (instr.background) is not a label: a declared UCD is never taken as one.
    assert "not included: pdcsap_flux, pdcsap_flux_err, sap_bkg." in note
    assert note.rstrip().endswith("sap_bkg.")
    assert "Processing note:" not in (envelope.get("votable_description") or "")


def test_a_second_export_replaces_the_processing_note():
    """Notes do not pile up when an exported product is exported again."""
    from skvo_veb.utils.lc_bridge import photometry_source_description
    from skvo_veb.utils.lc_bridge import METADATA_KEY_PHOTOMETRY_SOURCE

    meta = {METADATA_KEY_PHOTOMETRY_SOURCE: {"column": "mag", "unit": "mag", "omitted_columns": []}}
    once = photometry_source_description(meta, "Source text.")
    twice = photometry_source_description(meta, once)
    assert twice == once
    assert once.startswith("Source text.\n\nProcessing note:")


def test_export_description_for_default_column(volc):
    """The default column is described too."""
    from skvo_veb.utils.lc_bridge import _curvedash_to_export_volc

    lcd = volc_to_curvedash(volc, "tess.vot")
    envelope = _curvedash_to_export_volc(lcd).table.meta["vo_envelope"]  # the export path
    assert "column 'pdcsap_flux'" in envelope["table_description"]


def test_exported_votable_description_names_the_chosen_source_column(volc):
    """The file written by the page's Download button carries the statement."""
    lcd = volc_to_curvedash(volc, "tess.vot", primary_col="sap_flux")
    payload = " ".join(export_curvedash(lcd, "votable").decode("utf-8", errors="replace").split())
    assert "Processing note: this file holds one photometry series: column 'sap_flux'" in payload
    assert payload.index("All registered flux") < payload.index("Processing note:")


def test_without_a_main_mark_the_first_calibration_is_used_and_a_main_linear_one_is_refused(volc):
    """Several calibrations: the first in the file without a mark, the one marked main
    (meta.main, volightcurve conventions 5.18, our experiment) with one; a LinearFlux
    calibration is not stored yet, so the column is then not converted. The page says
    which kind in a few words; the export note names them."""
    from skvo_veb.utils.lc_bridge import _curvedash_to_export_volc, calibration_message
    from skvo_veb.utils.lc_config import PHOTCAL_KEY_ZP_MAG
    from volightcurve import PhotCal, PhotDM
    from volightcurve.photdm import LinearFluxZeroPoint

    linear = PhotDM(photcal=PhotCal(identifier="TEST/test.B/Jy", zero_point=LinearFluxZeroPoint(
        zp_flux=2.0, zp_flux_unit="Jy", zp_mag=4.0, zp_mag_unit="count/s")))  # neutral test values
    volc.calibrations["sap_flux"].append(linear)
    lcd = volc_to_curvedash(volc, "tess.vot", primary_col="sap_flux")
    assert PHOTCAL_KEY_ZP_MAG in lcd.metadata["photcal"]
    assert calibration_message(lcd.metadata) == "Pogson calibration used"
    note = _curvedash_to_export_volc(lcd).table.meta["vo_envelope"]["table_description"]
    assert "is used here (first in the file)" in note and "not kept: LinearFlux TEST/test.B/Jy" in note

    linear.photcal.main = True
    lcd = volc_to_curvedash(volc, "tess.vot", primary_col="sap_flux")
    assert PHOTCAL_KEY_ZP_MAG not in lcd.metadata["photcal"]
    assert calibration_message(lcd.metadata) == "LinearFlux calibration: not converted"


def test_the_calibration_marked_main_is_used_and_the_others_are_named(volc):
    """Several Pogson calibrations, one marked main: the host stores it and names the others."""
    from skvo_veb.utils.lc_bridge import _curvedash_to_export_volc, calibration_message
    from skvo_veb.utils.lc_config import PHOTCAL_KEY_ZP_MAG
    from volightcurve import PhotCal, PhotDM

    volc.calibrations["sap_flux"][0].photcal.identifier = "TEST/test.B/a"
    volc.calibrations["sap_flux"].append(  # neutral test values, not a real band
        PhotDM(photcal=PhotCal(zp_flux=1.0, zp_flux_unit="count/s", zp_mag=20.0,
                               identifier="TEST/test.B/b", main=True))
    )
    lcd = volc_to_curvedash(volc, "tess.vot", primary_col="sap_flux")
    assert lcd.metadata["photcal"][PHOTCAL_KEY_ZP_MAG] == 20.0
    assert calibration_message(lcd.metadata) == "Pogson calibration used"
    note = _curvedash_to_export_volc(lcd).table.meta["vo_envelope"]["table_description"]
    assert "Pogson (TEST/test.B/b) is used here (marked main)" in note
    assert "not kept: Pogson TEST/test.B/a" in note


def test_only_values_of_measure_groups_are_offered_with_their_plain_meaning():
    """Proposal 3.4 rule 5: a magnitude outside every measure group is not a dependent variable."""
    from astropy.table import Table
    from volightcurve import Measurement, PhotCal, PhotDM, PhotometryFilter, write_vo_lightcurve

    table = Table()
    table["time"] = np.array([60000.0, 60001.0])
    table["time"].unit, table["time"].meta = "d", {"ucd": "time.epoch"}
    table["diff_flux"] = np.array([1e-3, 2e-3])
    table["diff_flux"].unit, table["diff_flux"].meta = "Jy", {"ucd": "phot.flux"}
    table["diff_flux"].description = "Flux change since the reference image. Long details follow here"
    table["refmag"] = np.array([15.0, 15.0])
    table["refmag"].unit, table["refmag"].meta = "mag", {"ucd": "phot.mag"}
    calibration = PhotDM(photcal=PhotCal(zp_flux=3631.0, zp_flux_unit="Jy", zp_mag=0.0, zp_mag_unit="mag",
                                         mag_sys="AB"),
                         photometry_filter=PhotometryFilter(filter_id="Palomar/ZTF.g", name="ZTF g"))
    buffer = io.BytesIO()
    write_vo_lightcurve(buffer, table, "t", refposition="TOPOCENTER", timescale="UTC", timeorigin=2400000.5,
                        binary=False, calibrations={"diff_flux": [calibration]},
                        measurements=[Measurement({"time": "time.epoch", "diff_flux": "phot.flux"})])
    candidates = list_photometry_candidates(VOLightCurve(io.BytesIO(buffer.getvalue())))
    assert [c["column"] for c in candidates] == ["diff_flux"]
    assert photometry_select_options(candidates)[0]["label"].startswith(
        "diff_flux: Flux change since the reference image (Jy")
