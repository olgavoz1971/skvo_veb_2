"""Uploads skip rows whose observation time is empty, and say so.

Gaia DR4 epoch photometry with all bands, split per band, leaves empty times in the
BP and RP files for transits without a measurement in that band (for example
lc_1935008974466198016_Gbp.vot: 12 of 197 rows, time, flux and magnitude empty).
"""

from __future__ import annotations

import io
import json

import numpy as np
import pytest

from skvo_veb.utils.gp.ingest import pack_uploaded_lightcurve
from skvo_veb.utils.lc_bridge import drop_rows_without_time, ingest_lightcurve_file
from skvo_veb.utils.lc_config import METADATA_KEY_READINESS
from skvo_veb.utils.lc_readiness import readiness_message
from skvo_veb.utils.my_tools import PipeException
from volightcurve import read_lightcurve


def _votable(times: list[str]) -> bytes:
    """Builds a VOTable with a time origin; empty strings give empty time cells."""
    rows = "".join(
        f"<TR><TD>{t}</TD><TD>{'' if t == '' else 12.0 + 0.1 * i}</TD><TD>{i}</TD></TR>"
        for i, t in enumerate(times)
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<VOTABLE version="1.4" xmlns="http://www.ivoa.net/xml/VOTable/v1.3">
<RESOURCE type="results">
<TIMESYS ID="ts" timeorigin="2455197.5" timescale="TCB" refposition="BARYCENTER"/>
<TABLE name="epoch_photometry">
<FIELD name="bp_obs_time" datatype="double" unit="d" ucd="time.epoch" ref="ts"/>
<FIELD name="bp_mag" datatype="float" unit="mag" ucd="phot.mag;em.opt"/>
<FIELD name="transit_n" datatype="int"/>
<DATA><TABLEDATA>{rows}</TABLEDATA></DATA>
</TABLE></RESOURCE></VOTABLE>""".encode()


TIMES = ["1700.0", "", "1701.5", "", "1702.0", "NaN"]


def test_processor_upload_skips_rows_without_time_and_says_so():
    lcd = ingest_lightcurve_file(io.BytesIO(_votable(TIMES)), "split_bp.vot")
    assert len(lcd.lightcurve) == 3
    assert np.allclose(lcd.lightcurve["jd"], [2456897.5, 2456899.0, 2456899.5])
    text = readiness_message(lcd.metadata[METADATA_KEY_READINESS])
    assert text.startswith("3 rows without a value in bp_obs_time were skipped.")


def test_gp_upload_skips_rows_without_time_and_says_so():
    packet = json.loads(pack_uploaded_lightcurve(_votable(TIMES), "split_bp.vot"))
    assert packet["schema"]["time"] == "bp_obs_time"
    times = [row[0] for row in packet["data"]]  # rows are [time, value, error, flag]
    assert times == [1700.0, 1701.5, 1702.0]
    assert packet["meta"][METADATA_KEY_READINESS]["rows_without_time"] == 3


def test_complete_file_reports_nothing_skipped():
    lcd = ingest_lightcurve_file(io.BytesIO(_votable(["1700.0", "1701.0"])), "ok.vot")
    assert len(lcd.lightcurve) == 2
    text = readiness_message(lcd.metadata[METADATA_KEY_READINESS]) or ""
    assert "skipped" not in text


def test_no_time_at_all_is_an_error():
    volc = read_lightcurve(io.BytesIO(_votable(["", ""])), format="votable")
    with pytest.raises(PipeException, match="No row has an observation time"):
        drop_rows_without_time(volc)


def _votable_flux_and_mag(rows: list[tuple[str, str, str, str]]) -> bytes:
    """VOTable with time, flux, flux error and magnitude; empty strings are empty cells."""
    body = "".join(
        "<TR>" + "".join(f"<TD>{cell}</TD>" for cell in row) + "</TR>" for row in rows
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<VOTABLE version="1.4" xmlns="http://www.ivoa.net/xml/VOTable/v1.3">
<RESOURCE type="results">
<TIMESYS ID="ts" timeorigin="2455197.5" timescale="TCB" refposition="BARYCENTER"/>
<TABLE name="epoch_photometry">
<FIELD name="bp_obs_time" datatype="double" unit="d" ucd="time.epoch" ref="ts"/>
<FIELD name="bp_flux" datatype="float" unit="'electron'.s**-1" ucd="phot.flux;stat.mean"/>
<FIELD name="bp_flux_error" datatype="float" unit="'electron'.s**-1" ucd="stat.error;phot.flux;em.opt"/>
<FIELD name="bp_mag" datatype="float" unit="mag" ucd="phot.mag;em.opt"/>
<DATA><TABLEDATA>{body}</TABLEDATA></DATA>
</TABLE></RESOURCE></VOTABLE>""".encode()


ROWS = [
    ("1700.0", "100.0", "1.0", "15.0"),  # complete
    ("1700.5", "", "1.0", ""),  # only an error: dropped
    ("1701.0", "", "", ""),  # time only: dropped
    ("1701.5", "NaN", "", "15.2"),  # magnitude only: kept
    ("1702.0", "102.0", "", ""),  # flux only: kept
    ("", "", "", ""),  # nothing: dropped for the time
]


def test_rows_empty_in_the_chosen_photometry_are_skipped_and_said():
    """The upload page drops rows empty in its chosen column (bp_mag), not in all."""
    lcd = ingest_lightcurve_file(io.BytesIO(_votable_flux_and_mag(ROWS)), "split_bp.vot")
    assert np.allclose(lcd.lightcurve["jd"], [2456897.5, 2456899.0])
    report = lcd.metadata[METADATA_KEY_READINESS]
    assert (report["rows_without_time"], report["rows_without_photometry"]) == (1, 3)
    text = readiness_message(report)
    assert text.startswith(
        "1 row without a value in bp_obs_time was skipped. "
        "3 rows without a value in bp_mag were skipped."
    )


def test_gp_upload_skips_rows_without_photometry():
    packet = json.loads(pack_uploaded_lightcurve(_votable_flux_and_mag(ROWS), "split_bp.vot"))
    assert [row[0] for row in packet["data"]] == [1700.0, 1701.5, 1702.0]
    assert packet["meta"][METADATA_KEY_READINESS]["rows_without_photometry"] == 2


def test_no_photometry_at_all_is_an_error():
    from skvo_veb.utils.lc_bridge import drop_rows_without_photometry

    volc = read_lightcurve(
        io.BytesIO(_votable_flux_and_mag([("1700.0", "", "1.0", ""), ("1701.0", "", "", "")])),
        format="votable",
    )
    with pytest.raises(PipeException, match="No row has a flux or magnitude value"):
        drop_rows_without_photometry(volc)
