"""Small gettext bootstrap with a portable English default."""

from __future__ import annotations

import gettext
import locale
import os
from pathlib import Path
from typing import Mapping

from . import GETTEXT_DOMAIN

_SOURCE_LOCALE_DIR = Path(__file__).resolve().parent.parent / "locale"
_SYSTEM_LOCALE_DIR = Path("/usr/share/locale")


def _locale_dir() -> Path:
    """Prefer catalogs compiled in a checkout, else the installed system ones."""

    if _SOURCE_LOCALE_DIR.is_dir():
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
