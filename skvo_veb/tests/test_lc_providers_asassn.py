"""Host side of the ASAS-SN light curves: ingest and export.

The plugin itself is tested in ``lc_discovery``.
"""

from __future__ import annotations

import io

import numpy as np
from lc_discovery.providers.asassn.v3_lightcurve import V3Lightcurve
from lc_discovery.providers.asassn.v3_votable import issue_votable
from volightcurve import VOLightCurve

from skvo_veb.utils.lc_bridge import choose_columns, export_curvedash, volc_to_curvedash


def _issued() -> bytes:
    """Issues a light curve of two images, as the plugin does after a download."""

    def columns(flux):
        return {
            "flux": np.ma.array(flux),
            "flux_err": np.ma.array([0.1, 0.1]),
            "mag": np.ma.array([17.0, 16.9]),
            "mag_err": np.ma.array([0.05, 0.05]),
            "limit": np.ma.array([18.0, 18.0]),
            "detected": np.ma.array([1, 1]),
            "quality": np.ma.array([0, 0]),
        }

    return issue_votable(
        V3Lightcurve(
            kind="star",
            object_id="24883984",
            name="AV3_230522.84+474034.7",
            ra_deg=346.3451686,
            dec_deg=47.6762925,
            band_code="g",
            bjd=np.array([2459000.5, 2459001.5]),
            camera=["bs", "br"],
            sky_field=["F1", "F1"],
            values={
                "red": columns([120.0, 125.0]),
                "sub": columns([1.0, 6.0]),
                "sub_ref": columns([120.5, 125.5]),
            },
            metas={"red": {}, "sub": {}},
        )
    )


def test_asassn_camera_survives_export_roundtrip():
    """The camera of each image is the label and stays there through a CurveDash export."""
    volc = VOLightCurve(io.BytesIO(_issued()))
    lcd = volc_to_curvedash(volc, "asassn_g.vot")
    exported = VOLightCurve(
        io.BytesIO(export_curvedash(lcd, "votable_binary", profile="asassn"))
    )
    assert "camera" in exported.colnames
    assert list(exported["camera"]) == ["bs", "br"]


def test_each_photometry_type_is_paired_with_its_own_error():
    """The user can pick any type; its error comes from the same type."""
    volc = VOLightCurve(io.BytesIO(_issued()))
    assert choose_columns(volc).photometry == "mag"
    for name in ("flux", "mag", "flux_sub", "mag_sub", "flux_sub_ref", "mag_sub_ref"):
        choice = choose_columns(volc, photometry=name)
        assert (choice.error, choice.label) == (f"{name}_err", "camera")
