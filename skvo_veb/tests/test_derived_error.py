"""A magnitude without an error column gets one calculated by volightcurve.

The host keeps the file's own error column when there is one. Only when a magnitude
has none does it call ``VOLightCurve.derive_mag_error`` (the flux error over flux of
the magnitude's measurement first, else the flux's signal-to-noise ratio); the host
does no photometric arithmetic. The page says how the error was obtained, or why
there is none, and the export keeps volightcurve's description of the column.
"""

from __future__ import annotations

import io

import numpy as np
import pytest

from skvo_veb.components.column_choice import column_choice_payload, error_line
from skvo_veb.utils.lc_bridge import (
    DERIVED_ERROR_LARGE_MAG,
    NO_ERROR_PAIRED,
    choose_columns,
    export_curvedash,
    ingest_lightcurve_with_choice,
)
from volightcurve import read_lightcurve

N_ROWS = 12
LOW_SNR_ROWS = {2, 5}  # flux 10, flux error 5: signal-to-noise 2


def _votable(
    *,
    mag_error: bool = False,
    snr: bool = False,
    group: bool = True,
    clash: bool = False,
) -> bytes:
    """Builds a one-band VOTable: time, magnitude, flux and flux error in one PHOTCAL group.

    ``source_id`` comes first, as in Gaia files: a VOTable without a declared label
    column has its first column without a main role marked ``meta.id`` on reading,
    which would be the signal-to-noise column here.

    Args:
        mag_error (bool): Add a magnitude error column to the group.
        snr (bool): Add a signal-to-noise column (UCD ``stat.snr``) to the group.
        group (bool): Write the PHOTCAL group; without it nothing belongs to the magnitude.
        clash (bool): Add a column named ``g_mag_error`` outside the group, with no
            magnitude-error UCD, so it is not paired.
    """
    fields = [
        '<FIELD ID="source_id" name="source_id" datatype="long" ucd="meta.id;meta.main"/>',
        '<FIELD ID="g_obs_time" name="g_obs_time" datatype="double" unit="d" ucd="time.epoch" ref="ts"/>',
        '<FIELD ID="g_mag" name="g_mag" datatype="double" unit="mag" ucd="phot.mag;em.opt"/>',
        '<FIELD ID="g_flux" name="g_flux" datatype="double" unit="\'electron\'.s**-1" ucd="phot.flux"/>',
        '<FIELD ID="g_flux_error" name="g_flux_error" datatype="double" unit="\'electron\'.s**-1" ucd="stat.error;phot.flux"/>',
    ]
    refs = ["g_obs_time", "g_mag", "g_flux", "g_flux_error"]
    if mag_error:
        fields.append('<FIELD ID="g_mag_err" name="g_mag_err" datatype="double" unit="mag" ucd="stat.error;phot.mag"/>')
        refs.append("g_mag_err")
    if snr:
        fields.append('<FIELD ID="g_flux_over_error" name="g_flux_over_error" datatype="double" ucd="stat.snr;phot.flux"/>')
        refs.append("g_flux_over_error")
    if clash:
        fields.append('<FIELD ID="g_mag_error" name="g_mag_error" datatype="double" ucd="meta.code"/>')
    rows = []
    for i in range(N_ROWS):
        flux, flux_err = (10.0, 5.0) if i in LOW_SNR_ROWS else (900.0 + i, 3.0)
        cells = [1935008974466198016, 1000.0 + i, 15.0 + 0.01 * i, flux, flux_err]
        if mag_error:
            cells.append(0.05)
        if snr:
            cells.append(50.0)  # deliberately not flux / flux error: the SNR column wins
        if clash:
            cells.append(1)
        rows.append("<TR>" + "".join(f"<TD>{c}</TD>" for c in cells) + "</TR>")
    group_xml = ""
    if group:
        group_xml = (
            '<GROUP name="PHOTCAL" ID="phot_sys-g" ucd="phot" utype="PhotDM:PhotCal">'
            + "".join(f'<FIELDref ref="{r}"/>' for r in refs)
            + '<PARAM name="filterIdentifier" ucd="meta.id;instr.filter" '
            'utype="photDM:PhotometryFilter.identifier" datatype="char" arraysize="*" '
            'value="GAIA/GAIA4.G"/></GROUP>'
        )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<VOTABLE version="1.4" xmlns="http://www.ivoa.net/xml/VOTable/v1.3">
<RESOURCE type="results">
<TIMESYS ID="ts" timeorigin="2455197.5" timescale="TCB" refposition="BARYCENTER"/>
<TABLE name="t">{"".join(fields)}{group_xml}
<DATA><TABLEDATA>{"".join(rows)}</TABLEDATA></DATA>
</TABLE></RESOURCE></VOTABLE>""".encode()


def _export_text(lcd) -> str:
    """VOTable export as text with the XML line wrapping undone."""
    return " ".join(export_curvedash(lcd, "votable_text").decode().split())


def _read(payload: bytes):
    return read_lightcurve(io.BytesIO(payload), format="votable")


def test_magnitude_without_error_gets_volightcurves_column():
    volc = _read(_votable())
    expected = volc.derive_mag_error("g_mag")
    choice = choose_columns(volc)
    assert choice.photometry == "g_mag" and choice.error == "g_mag_error"
    assert choice.error_derived == expected.description
    assert choice.error_missing is None
    np.testing.assert_allclose(volc.table["g_mag_error"], expected, equal_nan=True)


def test_the_files_own_error_column_wins():
    volc = _read(_votable(mag_error=True, snr=True))
    choice = choose_columns(volc)
    assert choice.error == "g_mag_err"
    assert choice.error_derived is None and choice.error_missing is None
    assert "g_mag_error" not in volc.table.colnames


def test_flux_error_is_used_before_the_signal_to_noise_column():
    """The ratio is used only when the flux has no error (proposal 3.5, rule 4)."""
    choice = choose_columns(_read(_votable(snr=True)))
    assert "from g_flux_error and g_flux" in choice.error_derived


def test_flux_without_error_is_not_calculated():
    volc = _read(_votable())
    volc.table.remove_column("g_flux_error")
    choice = choose_columns(volc, photometry="g_flux")
    assert choice.error is None and choice.error_derived is None
    assert choice.error_missing == f"{NO_ERROR_PAIRED} The table has no flux error column."


def test_no_calibration_group_says_why():
    choice = choose_columns(_read(_votable(group=False)))
    assert choice.error is None
    assert choice.error_missing.startswith(
        f"{NO_ERROR_PAIRED} The table has no magnitude error column. It cannot be calculated:"
    )
    assert "no calibration group" in choice.error_missing


def test_an_existing_column_of_that_name_is_never_overwritten():
    volc = _read(_votable(clash=True))
    choice = choose_columns(volc)
    assert choice.error is None
    assert "'g_mag_error' exists but is not paired" in choice.error_missing
    assert list(volc.table["g_mag_error"]) == [1] * N_ROWS


def test_large_errors_are_counted_and_reported():
    choice = choose_columns(_read(_votable()))
    assert choice.error_large_rows == len(LOW_SNR_ROWS)
    line = error_line(column_choice_payload(choice))
    assert line.startswith("Error column: g_mag_error, calculated (the file has none).")
    assert (
        f"{len(LOW_SNR_ROWS)} rows have an error above {DERIVED_ERROR_LARGE_MAG:g} mag"
        in line
    )


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"mag_error": True}, "Error column: g_mag_err"),
        ({"group": False}, f"Error column: none. {NO_ERROR_PAIRED} The table has no magnitude error column."),
    ],
)
def test_error_line_for_a_paired_or_a_missing_error(kwargs, expected):
    line = error_line(column_choice_payload(choose_columns(_read(_votable(**kwargs)))))
    assert line.startswith(expected)
    assert "calculated (the file has none)" not in line


def test_rows_dropped_later_keep_the_calculated_error_aligned():
    payload = _votable().replace(b"<TD>1003.0</TD>", b"<TD></TD>")  # row 3 has no time
    lcd, choice = ingest_lightcurve_with_choice(io.BytesIO(payload), "g.vot")
    assert choice.error == "g_mag_error"
    expected = _read(_votable()).derive_mag_error("g_mag")
    kept = np.delete(np.asarray(expected, dtype=float), 3)
    np.testing.assert_allclose(lcd.phot_err.to_numpy(dtype=float), kept)


def test_export_keeps_the_description_and_says_it_is_calculated():
    lcd, choice = ingest_lightcurve_with_choice(io.BytesIO(_votable()), "g.vot")
    text = _export_text(lcd)
    assert "Uncertainty of g_mag, derived by volightcurve from" in text
    assert "with its uncertainty 'g_mag_error' calculated by volightcurve" in text


def test_export_of_a_files_own_error_has_no_derived_description():
    lcd, _choice = ingest_lightcurve_with_choice(io.BytesIO(_votable(mag_error=True)), "g.vot")
    text = _export_text(lcd)
    assert "derived by volightcurve" not in text
    assert "with its uncertainty from column 'g_mag_err'" in text
