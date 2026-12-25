"""One column choice for every page: time, photometry, error and label (``choose_columns``).

The two-band file copies the layout of Gaia DR4 epoch photometry with all bands
(lc_1935008974466198016.vot): each band's time, flux, flux error and magnitude are
FIELDrefs of that band's PHOTCAL group, and BP is empty on transits without a BP
measurement.
"""

from __future__ import annotations

import io

import numpy as np
import pytest

from skvo_veb.utils.lc_bridge import (
    NO_LABEL,
    ROWS_WITHOUT_PHOTOMETRY_ATTR,
    ROWS_WITHOUT_TIME_ATTR,
    TIME_CHOSEN,
    TIME_FIRST_OF_SEVERAL,
    TIME_LINKED,
    choose_columns,
    drop_rows_empty_in_choice,
)
from skvo_veb.utils.my_tools import PipeException
from volightcurve import read_lightcurve

N_ROWS = 40  # label candidates are checked for per-row stamps from 30 rows on
BP_EMPTY = {3, 7, 11}  # transits without a BP measurement


def _two_band_votable() -> bytes:
    """Builds a G + BP epoch photometry VOTable with PHOTCAL groups."""
    rows = []
    for i in range(N_ROWS):
        bp = ["", "", "", ""] if i in BP_EMPTY else [
            f"{1000.02 + i}", f"{16.0 + 0.01 * i}", f"{500.0 + i}", "5.0"
        ]
        cells = [
            "1935008974466198016", f"{i % 2}",
            f"{1000.0 + i}", f"{15.0 + 0.01 * i}", f"{900.0 + i}", "3.0",
            *bp,
        ]
        rows.append("<TR>" + "".join(f"<TD>{c}</TD>" for c in cells) + "</TR>")

    def band(prefix: str) -> str:
        return f"""
<FIELD ID="{prefix}_obs_time" name="{prefix}_obs_time" datatype="double" unit="d" ucd="time.epoch" ref="ts"/>
<FIELD ID="{prefix}_mag" name="{prefix}_mag" datatype="float" unit="mag" ucd="phot.mag;em.opt"/>
<FIELD ID="{prefix}_flux" name="{prefix}_flux" datatype="double" unit="'electron'.s**-1" ucd="phot.flux;stat.mean"/>
<FIELD ID="{prefix}_flux_error" name="{prefix}_flux_error" datatype="float" unit="'electron'.s**-1" ucd="stat.error;phot.flux;em.opt"/>"""

    def group(prefix: str, ident: str) -> str:
        return f"""
<GROUP name="PHOTCAL" ID="phot_sys-{prefix}" ucd="phot" utype="PhotDM:PhotCal">
<FIELDref ref="{prefix}_flux"/><FIELDref ref="{prefix}_flux_error"/>
<FIELDref ref="{prefix}_mag"/><FIELDref ref="{prefix}_obs_time"/>
<PARAM name="filterIdentifier" ucd="meta.id;instr.filter" utype="photDM:PhotometryFilter.identifier" datatype="char" arraysize="*" value="{ident}"/>
<PARAM name="magnitudeSystem" ucd="meta.code" utype="photDM:PhotCal.magnitudeSystem.type" datatype="char" arraysize="*" value="Vega"/>
</GROUP>"""

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<VOTABLE version="1.4" xmlns="http://www.ivoa.net/xml/VOTable/v1.3">
<RESOURCE type="results">
<TIMESYS ID="ts" timeorigin="2455197.5" timescale="TCB" refposition="BARYCENTER"/>
<TABLE name="t">
<FIELD name="source_id" datatype="long" ucd="meta.id;meta.main"/>
<FIELD name="transit_acq_flags" datatype="short" ucd="meta.code.qual"/>
{band("g")}{band("bp")}{group("g", "GAIA/GAIA4.G")}{group("bp", "GAIA/GAIA4.Gbp")}
<DATA><TABLEDATA>{"".join(rows)}</TABLEDATA></DATA>
</TABLE></RESOURCE></VOTABLE>""".encode()


def _votable_without_groups(time_fields: list[str]) -> bytes:
    """Builds a one-magnitude VOTable with the given time columns and no PHOTCAL group."""
    fields = "".join(
        f'<FIELD name="{name}" datatype="double" unit="d" ucd="time.epoch" ref="ts"/>'
        for name in time_fields
    )
    rows = "".join(
        "<TR>" + "".join(f"<TD>{2459000.0 + i}</TD>" for _ in time_fields)
        + f"<TD>{12.0 + 0.01 * i}</TD></TR>"
        for i in range(N_ROWS)
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<VOTABLE version="1.4" xmlns="http://www.ivoa.net/xml/VOTable/v1.3">
<RESOURCE type="results">
<TIMESYS ID="ts" timeorigin="0" timescale="UTC" refposition="TOPOCENTER"/>
<TABLE name="t">{fields}
<FIELD name="mag" datatype="float" unit="mag" ucd="phot.mag"/>
<DATA><TABLEDATA>{rows}</TABLEDATA></DATA>
</TABLE></RESOURCE></VOTABLE>""".encode()


def _read(payload: bytes):
    return read_lightcurve(io.BytesIO(payload), format="votable")


def test_defaults_take_the_first_set():
    """First magnitude column, its own band's time column, the first label."""
    choice = choose_columns(_read(_two_band_votable()))
    assert choice.photometry == "g_mag"
    assert (choice.time, choice.time_reason) == ("g_obs_time", TIME_LINKED)
    # No magnitude error in the file: volightcurve calculates one from G's own flux and
    # flux error (test_derived_error.py); another column's errors are never borrowed.
    assert choice.error == "g_mag_error" and choice.error_derived
    assert choice.label == "source_id"
    assert choice.label_candidates == ["source_id", "transit_acq_flags"]
    assert choice.time_candidates == ["g_obs_time", "bp_obs_time"]
    assert [c["column"] for c in choice.photometry_candidates] == [
        "g_mag", "bp_mag", "g_flux", "bp_flux",
    ]


def test_another_band_brings_its_own_time_and_error():
    """Choosing BP flux takes the BP time and the BP flux error from the same group."""
    choice = choose_columns(_read(_two_band_votable()), photometry="bp_flux")
    assert (choice.time, choice.time_reason) == ("bp_obs_time", TIME_LINKED)
    assert choice.error == "bp_flux_error"


def test_user_picks_time_and_label():
    """A picked time column and label column are used as given."""
    choice = choose_columns(
        _read(_two_band_votable()), photometry="bp_mag", time="g_obs_time",
        label="transit_acq_flags",
    )
    assert (choice.time, choice.time_reason) == ("g_obs_time", TIME_CHOSEN)
    assert choice.label == "transit_acq_flags"


def test_no_label():
    """``NO_LABEL`` gives no label column; the candidates are still listed."""
    choice = choose_columns(_read(_two_band_votable()), label=NO_LABEL)
    assert choice.label is None
    assert choice.label_candidates == ["source_id", "transit_acq_flags"]


@pytest.mark.parametrize(
    "kwargs",
    [{"photometry": "source_id"}, {"time": "g_mag"}, {"label": "g_obs_time"}],
)
def test_a_column_that_is_not_a_candidate_is_refused(kwargs):
    """A pick outside the candidates raises instead of being replaced by a default."""
    with pytest.raises(ValueError, match="is not a"):
        choose_columns(_read(_two_band_votable()), **kwargs)


def test_only_time_column():
    """One time column and no group: the reader puts it into the measurement, which links it."""
    choice = choose_columns(_read(_votable_without_groups(["jd"])))
    assert (choice.time, choice.time_reason) == ("jd", TIME_LINKED)


def test_several_unlinked_time_columns_use_the_first_and_say_so():
    """Several time columns and no group: the first, marked so the page can report it."""
    choice = choose_columns(_read(_votable_without_groups(["t1", "t2"])))
    assert (choice.time, choice.time_reason) == ("t1", TIME_FIRST_OF_SEVERAL)


def test_rows_are_dropped_for_the_chosen_band_only():
    """BP drops its empty transits; G, read from the same file, drops none."""
    volc = _read(_two_band_votable())
    n_no_time, n_no_phot = drop_rows_empty_in_choice(
        volc, choose_columns(volc, photometry="bp_mag")
    )
    assert (n_no_time, n_no_phot) == (len(BP_EMPTY), 0)
    assert len(volc.table) == N_ROWS - len(BP_EMPTY)
    assert getattr(volc, ROWS_WITHOUT_TIME_ATTR) == len(BP_EMPTY)
    assert np.isfinite(np.asarray(volc.table["bp_mag"], dtype=float)).all()

    volc = _read(_two_band_votable())
    assert drop_rows_empty_in_choice(volc, choose_columns(volc)) == (0, 0)
    assert len(volc.table) == N_ROWS


def test_photometry_missing_with_a_time_is_counted_separately():
    """A BP time with no BP magnitude counts as a row without photometry."""
    volc = _read(_two_band_votable())
    volc.table["bp_obs_time"][3] = 1003.02
    volc.table["bp_obs_time"].mask[3] = False
    n_no_time, n_no_phot = drop_rows_empty_in_choice(
        volc, choose_columns(volc, photometry="bp_mag")
    )
    assert (n_no_time, n_no_phot) == (len(BP_EMPTY) - 1, 1)
    assert getattr(volc, ROWS_WITHOUT_PHOTOMETRY_ATTR) == 1


def test_no_row_left_is_an_error():
    """If no row has both a time and photometry, the upload fails with a message."""
    volc = _read(_two_band_votable())
    volc.table["bp_mag"].mask[:] = True
    choice = choose_columns(volc, photometry="bp_flux")
    choice = type(choice)(**{**choice.__dict__, "photometry": "bp_mag"})
    with pytest.raises(PipeException, match="No row has both"):
        drop_rows_empty_in_choice(volc, choice)


LEGACY_DAT = """# JD0=2400000
# mag0=10
# jd phot flux_error label
59857.2886 -0.0615 0.002 0
59857.2893 -0.0646 0.003 0
59857.2900 -0.0601 0.002 1
"""


def test_text_file_phot_takes_flux_error():
    """Older Skvo exports wrote the error of ``phot`` as ``flux_error``; volightcurve marks it."""
    from skvo_veb.utils.lc_bridge import ingest_volightcurve_file

    volc = ingest_volightcurve_file(io.BytesIO(LEGACY_DAT.encode()), "legacy_lc.dat")
    choice = choose_columns(volc)
    assert (choice.photometry, choice.error) == ("phot", "flux_error")


def test_phot_takes_the_error_of_its_own_kind_only():
    """With another error column in the file, ``phot`` gets no borrowed error."""
    rows = "".join(
        f"<TR><TD>{59857.0 + i}</TD><TD>{-0.06 + 0.001 * i}</TD><TD>0.002</TD><TD>0.01</TD></TR>"
        for i in range(3)
    )
    payload = f"""<?xml version="1.0" encoding="UTF-8"?>
<VOTABLE version="1.4" xmlns="http://www.ivoa.net/xml/VOTable/v1.3">
<RESOURCE type="results">
<TIMESYS ID="ts" timeorigin="2400000" timescale="UTC" refposition="TOPOCENTER"/>
<TABLE name="t">
<FIELD name="jd" datatype="double" unit="d" ucd="time.epoch" ref="ts"/>
<FIELD name="phot" datatype="double" unit="mag" ucd="phot.mag"/>
<FIELD name="flux_error" datatype="double" ucd="stat.error;phot.flux"/>
<FIELD name="other_err" datatype="double" unit="mag" ucd="stat.error;phot.mag"/>
<DATA><TABLEDATA>{rows}</TABLEDATA></DATA>
</TABLE></RESOURCE></VOTABLE>""".encode()
    choice = choose_columns(_read(payload))
    assert choice.photometry == "phot"
    assert choice.error != "flux_error"
