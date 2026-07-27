from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from shanling_control import i18n


class LocaleLookupTests(unittest.TestCase):
    def test_source_catalog_directory_wins_when_present(self) -> None:
        if not i18n._has_catalogs(i18n._SOURCE_LOCALE_DIR):
            self.skipTest("catalogs are not compiled in this checkout")
        self.assertEqual(i18n._locale_dir(), i18n._SOURCE_LOCALE_DIR)

    def test_system_directory_is_the_fallback(self) -> None:
        self.assertEqual(i18n._SYSTEM_LOCALE_DIR, Path("/usr/share/locale"))

    def test_missing_source_directory_falls_back_to_system(self) -> None:
        missing = Path("/nonexistent/shanling-control-source-locale")
        with patch.object(i18n, "_SOURCE_LOCALE_DIR", missing):
            self.assertEqual(i18n._locale_dir(), i18n._SYSTEM_LOCALE_DIR)

    def test_source_directory_without_catalogs_falls_back_to_system(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp)
            with patch.object(i18n, "_SOURCE_LOCALE_DIR", empty):
                self.assertEqual(i18n._locale_dir(), i18n._SYSTEM_LOCALE_DIR)

    def test_source_directory_with_catalog_wins(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            populated = Path(tmp)
            catalog_dir = populated / "ru" / "LC_MESSAGES"
            catalog_dir.mkdir(parents=True)
            (catalog_dir / f"{i18n.GETTEXT_DOMAIN}.mo").write_bytes(b"")
            with patch.object(i18n, "_SOURCE_LOCALE_DIR", populated):
                self.assertEqual(i18n._locale_dir(), populated)

    def test_unset_language_follows_the_system_locale(self) -> None:
        self.assertIsNone(i18n._requested_languages({}))

    def test_blank_language_follows_the_system_locale(self) -> None:
        self.assertIsNone(i18n._requested_languages({"SHANLING_CONTROL_LANGUAGE": "  "}))

    def test_system_keyword_follows_the_system_locale(self) -> None:
        self.assertIsNone(i18n._requested_languages({"SHANLING_CONTROL_LANGUAGE": "system"}))

    def test_explicit_language_overrides(self) -> None:
        self.assertEqual(
            i18n._requested_languages({"SHANLING_CONTROL_LANGUAGE": "pt-BR"}),
            ["pt_BR"],
        )


if __name__ == "__main__":
    unittest.main()
