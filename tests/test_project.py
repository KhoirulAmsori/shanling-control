from __future__ import annotations

from pathlib import Path
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
EXCLUDED_PARTS = {".venv", "site-packages", "__pycache__", ".git", "build", "dist"}


class ProjectTests(unittest.TestCase):
    def test_python_sources_compile(self) -> None:
        for path in ROOT.rglob("*.py"):
            if EXCLUDED_PARTS.intersection(path.parts):
                continue
            compile(path.read_text(encoding="utf-8"), str(path), "exec")

    def test_shell_scripts_parse(self) -> None:
        scripts = [ROOT / "run.sh", *sorted((ROOT / "scripts").glob("*.sh"))]
        completed = subprocess.run(
            ["bash", "-n", *map(str, scripts)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_required_project_files_exist(self) -> None:
        for name in (
            "README.md", "PROTOCOL.md", "CHANGELOG.md", "LICENSE",
            "requirements.txt", "run.sh", "shanling_control.py", "drivers.py",
            "translation_catalog.py", "scripts/update-catalog-markers.py",
            "locale/ru/LC_MESSAGES/shanling-usb-control.mo",
        ):
            self.assertTrue((ROOT / name).is_file(), name)

    def test_launcher_handles_language_before_starting_python(self) -> None:
        launcher = (ROOT / "run.sh").read_text(encoding="utf-8")
        self.assertIn("--language)", launcher)
        self.assertIn("SHANLING_CONTROL_LANGUAGE", launcher)
        source = (ROOT / "shanling_control.py").read_text(encoding="utf-8")
        self.assertLess(
            source.index("sys.argv = _consume_language_argument(sys.argv)"),
            source.index("from i18n import _"),
        )

    def test_async_driver_lifetime_guards_are_present(self) -> None:
        source = (ROOT / "shanling_control.py").read_text(encoding="utf-8")
        self.assertIn("_retired_drivers", source)
        self.assertIn("key not in self._pending_values", source)
        self.assertIn('kind == "initial"', source)

    def test_source_hygiene_excludes_virtual_environment(self) -> None:
        inspected = []
        for path in ROOT.rglob("*.py"):
            if EXCLUDED_PARTS.intersection(path.parts):
                continue
            inspected.append(path)
            self.assertNotIn("\t", path.read_text(encoding="utf-8"), str(path))
        self.assertTrue(any(path.name == "drivers.py" for path in inspected))
        self.assertFalse(any(".venv" in path.parts for path in inspected))


if __name__ == "__main__":
    unittest.main()
