"""Chooses the object-name resolver from the ``NAME_RESOLVER`` setting."""

from __future__ import annotations

from collections.abc import Callable

from skvo_veb.config import Config
from skvo_veb.utils.simbad_resolver import SimbadResolveResult, resolve_simbad_name
from skvo_veb.utils.vsx_resolver import resolve_vsx_name


def get_name_resolver() -> tuple[Callable[[str], SimbadResolveResult], str]:
    """Returns the configured name resolver and its label for the user.

    Returns:
        tuple: The resolver function and its display label (``"Simbad"`` or ``"VSX"``).

    Raises:
        ValueError: If ``NAME_RESOLVER`` is not ``simbad`` or ``vsx``.
    """
    if Config.name_resolver() == "vsx":
        return resolve_vsx_name, "VSX"
    return resolve_simbad_name, "Simbad"
