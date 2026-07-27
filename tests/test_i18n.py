from __future__ import annotations

from pathlib import Path
import unittest

from shanling_control import i18n


class LocaleLookupTests(unittest.TestCase):
    def test_source_catalog_directory_wins_when_present(self) -> None:
        if not i18n._SOURCE_LOCALE_DIR.is_dir():
            self.skipTest("catalogs are not compiled in this checkout")
        self.assertEqual(i18n._locale_dir(), i18n._SOURCE_LOCALE_DIR)

    def test_system_directory_is_the_fallback(self) -> None:
        self.assertEqual(i18n._SYSTEM_LOCALE_DIR, Path("/usr/share/locale"))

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
