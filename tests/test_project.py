from __future__ import annotations

from pathlib import Path
import subprocess
import sys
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
        scripts = sorted((ROOT / "scripts").glob("*.sh"))
        self.assertTrue(scripts, "no shell scripts were found")
        completed = subprocess.run(
            ["bash", "-n", *map(str, scripts)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_portable_launcher_is_gone(self) -> None:
        self.assertFalse((ROOT / "run.sh").exists())
        self.assertFalse((ROOT / "requirements.txt").exists())

    def test_required_project_files_exist(self) -> None:
        for name in (
            "README.md", "PROTOCOL.md", "CHANGELOG.md", "LICENSE",
            "shanling_control/app.py", "shanling_control/drivers/__init__.py",
            "shanling_control/translation_catalog.py",
            "scripts/update-catalog-markers.py",
            "po/ru.po",
        ):
            self.assertTrue((ROOT / name).is_file(), name)

    def test_language_is_applied_before_the_catalog_is_imported(self) -> None:
        source = (ROOT / "shanling_control" / "app.py").read_text(encoding="utf-8")
        self.assertLess(
            source.index("sys.argv = _consume_language_argument(sys.argv)"),
            source.index("from .i18n import _"),
        )

    def test_async_driver_lifetime_guards_are_present(self) -> None:
        source = (ROOT / "shanling_control" / "app.py").read_text(encoding="utf-8")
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
        self.assertTrue(any(path.name == "base.py" for path in inspected))
        self.assertFalse(any(".venv" in path.parts for path in inspected))

    def test_catalog_markers_script_matches_committed_catalog(self) -> None:
        destination = ROOT / "shanling_control" / "translation_catalog.py"
        stray_root_catalog = ROOT / "translation_catalog.py"
        original = destination.read_text(encoding="utf-8")
        try:
            destination.unlink()
            completed = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "update-catalog-markers.py")],
                capture_output=True,
                text=True,
                check=False,
                cwd=ROOT,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertTrue(destination.is_file())
            generated = destination.read_text(encoding="utf-8")
            self.assertFalse(stray_root_catalog.exists())
        finally:
            destination.write_text(original, encoding="utf-8")
            if stray_root_catalog.exists():
                stray_root_catalog.unlink()
        self.assertEqual(generated, original)


if __name__ == "__main__":
    unittest.main()
