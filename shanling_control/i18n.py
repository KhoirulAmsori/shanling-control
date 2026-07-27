"""Small gettext bootstrap that follows the system locale by default.

Set SHANLING_CONTROL_LANGUAGE to force a specific language, or to the
values "system"/"auto" to explicitly request the system default. Catalogs
compiled in a source checkout are preferred over the ones installed under
/usr/share/locale, but only when that checkout directory actually contains
a compiled catalog for this project's gettext domain.
"""

from __future__ import annotations

import gettext
import locale
import os
from collections.abc import Mapping
from pathlib import Path

from . import GETTEXT_DOMAIN

_SOURCE_LOCALE_DIR = Path(__file__).resolve().parent.parent / "locale"
_SYSTEM_LOCALE_DIR = Path("/usr/share/locale")


def _has_catalogs(directory: Path) -> bool:
    """Return True if directory contains a compiled catalog for our domain."""

    return any(directory.glob(f"*/LC_MESSAGES/{GETTEXT_DOMAIN}.mo"))


def _locale_dir() -> Path:
    """Prefer catalogs compiled in a checkout, else the installed system ones.

    Installed into site-packages, the source checkout path can coincide with
    the site-packages root itself, so merely existing is not enough: an
    unrelated package could ship a top-level "locale/" directory there and
    silently shadow the real, installed system catalogs. Require an actual
    compiled catalog for this project's domain before preferring it.
    """

    if _SOURCE_LOCALE_DIR.is_dir() and _has_catalogs(_SOURCE_LOCALE_DIR):
        return _SOURCE_LOCALE_DIR
    return _SYSTEM_LOCALE_DIR


def _requested_languages(environ: Mapping[str, str] | None = None) -> list[str] | None:
    """Return the forced language list, or None to follow the system locale."""

    source = os.environ if environ is None else environ
    requested = source.get("SHANLING_CONTROL_LANGUAGE", "").strip()
    if not requested or requested.lower() in {"system", "auto"}:
        return None
    return [requested.replace("-", "_")]


def _load_translation() -> gettext.NullTranslations:
    languages = _requested_languages()
    if languages is None:
        try:
            locale.setlocale(locale.LC_ALL, "")
        except locale.Error:
            pass
    return gettext.translation(
        GETTEXT_DOMAIN,
        localedir=_locale_dir(),
        languages=languages,
        fallback=True,
    )

_TRANSLATION = _load_translation()
_ = _TRANSLATION.gettext
ngettext = _TRANSLATION.ngettext
