"""Small gettext bootstrap with a portable English default."""

from __future__ import annotations

import gettext
import locale
import os
from pathlib import Path

from app_meta import GETTEXT_DOMAIN

_LOCALE_DIR = Path(__file__).resolve().parent / "locale"


def _requested_languages() -> list[str] | None:
    requested = os.environ.get("SHANLING_CONTROL_LANGUAGE", "en").strip()
    if requested.lower() in {"system", "auto"}:
        return None
    if not requested:
        return ["en"]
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
        localedir=_LOCALE_DIR,
        languages=languages,
        fallback=True,
    )

_TRANSLATION = _load_translation()
_ = _TRANSLATION.gettext
ngettext = _TRANSLATION.ngettext
