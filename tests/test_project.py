from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED_PARTS = {".venv", "site-packages", "__pycache__", ".git", "build", "dist"}


def _is_excluded(path: Path) -> bool:
    """Match exclusions against the path *below* ROOT, never the absolute one.

    An RPM buildroot unpacks the sources under /builddir/build/BUILD/..., so an
    absolute path carries a "build" component that has nothing to do with this
    project. Testing path.parts there excluded every file in the tree and made
    the hygiene checks pass vacuously while %check failed on the guard below.
    """

    return bool(EXCLUDED_PARTS.intersection(path.relative_to(ROOT).parts))


class ProjectTests(unittest.TestCase):
    def test_python_sources_compile(self) -> None:
        for path in ROOT.rglob("*.py"):
            if _is_excluded(path):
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

    def test_exclusions_ignore_directories_above_the_project(self) -> None:
        """A build directory ABOVE the checkout must not exclude the checkout.

        Regression guard: an RPM buildroot places the sources under
        /builddir/build/BUILD/..., and matching EXCLUDED_PARTS against the
        absolute path made every source file look excluded, so %check failed
        in Copr while passing locally.
        """

        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            outer = Path(directory) / "build" / "BUILD" / "project"
            (outer / "pkg").mkdir(parents=True)
            kept = outer / "pkg" / "module.py"
            kept.write_text("x = 1\n", encoding="utf-8")
            dropped = outer / "build" / "generated.py"
            dropped.parent.mkdir(parents=True)
            dropped.write_text("y = 2\n", encoding="utf-8")

            import tests.test_project as module

            original = module.ROOT
            try:
                module.ROOT = outer
                self.assertFalse(module._is_excluded(kept))
                self.assertTrue(module._is_excluded(dropped))
            finally:
                module.ROOT = original

    def test_source_hygiene_excludes_virtual_environment(self) -> None:
        inspected = []
        for path in ROOT.rglob("*.py"):
            if _is_excluded(path):
                continue
            inspected.append(path)
            self.assertNotIn("\t", path.read_text(encoding="utf-8"), str(path))
        self.assertTrue(any(path.name == "base.py" for path in inspected))
        self.assertFalse(any(".venv" in p.relative_to(ROOT).parts for p in inspected))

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
