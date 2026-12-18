"""Where the period and the epoch of a light curve come from, for the issued files.

A page that tracks the origin records it when it sets a value: from the archive file,
from the search catalogue, or from VSX. A value that no longer equals its record was
changed by the user. The notes go into the descriptions of the ``period`` and ``epoch``
PARAMs that volightcurve writes.
"""

from __future__ import annotations

from skvo_veb.utils.lc_config import DEFAULT_EPOCH_JD

METADATA_KEY_EPHEMERIS_ORIGIN = "ephemeris_origin"
NOTE_FILE = "From the archive file."
NOTE_USER = "Entered by the user."


def epoch_is_set(epoch) -> bool:
    """Tells whether a CurveDash epoch is a real value (not missing or the default)."""
    return epoch is not None and float(epoch) != float(DEFAULT_EPOCH_JD)


def start_ephemeris_origin(lcd) -> None:
    """Starts tracking: the values the curve has now come from its file."""
    lcd.metadata[METADATA_KEY_EPHEMERIS_ORIGIN] = {}
    record_ephemeris_origin(lcd, period_note=NOTE_FILE, epoch_note=NOTE_FILE)


def record_ephemeris_origin(
    lcd,
    *,
    period_note: str | None = None,
    epoch_note: str | None = None,
    epoch_converted: bool = True,
) -> None:
    """Records where the current period and epoch come from.

    Args:
        lcd: ``CurveDash`` (changed in place).
        period_note (str, optional): Origin of the current period; ``None`` leaves its record.
        epoch_note (str, optional): Origin of the current epoch; ``None`` leaves its record.
        epoch_converted (bool): The epoch is in the time scale and reference position of
            the light curve. False for a catalogue value whose time system is not converted.
    """
    origin = dict(lcd.metadata.get(METADATA_KEY_EPHEMERIS_ORIGIN) or {})
    if period_note is not None and lcd.period:
        origin["period"] = {"value": float(lcd.period), "note": period_note}
    if epoch_note is not None and epoch_is_set(lcd.epoch):
        origin["epoch"] = {
            "value": float(lcd.epoch), "note": epoch_note, "converted": bool(epoch_converted),
        }
    lcd.metadata[METADATA_KEY_EPHEMERIS_ORIGIN] = origin


def ephemeris_notes(lcd) -> tuple[str | None, str | None]:
    """The notes of the current period and epoch.

    Args:
        lcd: ``CurveDash``.

    Returns:
        tuple: Period note and epoch note. ``None`` for a value that is not set, and for
        both when the page does not track the origin.
    """
    origin = (lcd.metadata or {}).get(METADATA_KEY_EPHEMERIS_ORIGIN)
    if origin is None:
        return None, None

    def note(name, value, tolerance):
        record = origin.get(name)
        if record and abs(record["value"] - float(value)) <= tolerance:
            return record["note"]
        return NOTE_USER

    period_note = note("period", lcd.period, 1e-12 * abs(float(lcd.period))) if lcd.period else None
    epoch_note = note("epoch", lcd.epoch, 1e-6) if epoch_is_set(lcd.epoch) else None
    return period_note, epoch_note


def epoch_is_converted(lcd) -> bool:
    """Tells whether the current epoch is in the time system of the light curve.

    False only while the epoch is still the recorded value of a source whose time system
    was not converted (VSX, a search catalogue). An epoch typed by the user is taken to be
    in the time system of the light curve, which the page shows.

    Args:
        lcd: ``CurveDash``.

    Returns:
        bool: The flag for ``epoch_converted`` of volightcurve.
    """
    record = ((lcd.metadata or {}).get(METADATA_KEY_EPHEMERIS_ORIGIN) or {}).get("epoch")
    if not record or not epoch_is_set(lcd.epoch) or abs(record["value"] - float(lcd.epoch)) > 1e-6:
        return True
    return record.get("converted", True)
