from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_generator():
    path = ROOT / "scripts" / "generate-udev-rules.py"
    spec = importlib.util.spec_from_file_location("generate_udev_rules", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class UdevRuleTests(unittest.TestCase):
    def test_committed_rule_matches_the_registry(self) -> None:
        generator = _load_generator()
        committed = (ROOT / "data" / "70-shanling-control.rules").read_text(encoding="utf-8")
        self.assertEqual(
            generator.render(),
            committed,
            "run scripts/generate-udev-rules.py and commit the regenerated rule",
        )

    def test_every_registered_product_id_is_covered(self) -> None:
        from shanling_control.device_registry import PROFILES

        committed = (ROOT / "data" / "70-shanling-control.rules").read_text(encoding="utf-8")
        for profile in PROFILES:
            for product_id in profile.product_ids:
                self.assertIn(
                    f'ATTR{{idProduct}}=="{product_id:04x}"',
                    committed,
                    f"{profile.key} product id {product_id:04x} has no udev rule",
                )


if __name__ == "__main__":
    unittest.main()


class PrivilegedHelperTests(unittest.TestCase):
    def test_helper_is_executable(self) -> None:
        helper = ROOT / "data" / "shanling-control-authorize"
        self.assertTrue(helper.is_file(), "the privileged helper is missing")
        self.assertTrue(helper.stat().st_mode & 0o111, "the helper is not executable")

    def test_helper_compiles(self) -> None:
        helper = ROOT / "data" / "shanling-control-authorize"
        compile(helper.read_text(encoding="utf-8"), str(helper), "exec")

    def test_helper_keeps_its_validation_checks(self) -> None:
        source = (ROOT / "data" / "shanling-control-authorize").read_text(encoding="utf-8")
        for probe in (
            "PKEXEC_UID",
            "not the expected USB character device",
            "USB address belongs to a different device",
            "USB node changed during authorization",
            "trusted setfacl executable not found",
        ):
            self.assertIn(probe, source, f"the helper lost the {probe!r} check")

    def test_helper_runs_python_in_isolated_mode(self) -> None:
        """pkexec clears the environment, but not sys.path[0].

        Run as a plain script the interpreter prepends the helper's own
        directory to sys.path, so a module dropped beside it would be imported
        by a root process. From a checkout that directory is user-writable.
        The -I flag restores the isolation the previous `python3 -I -c` form
        had.
        """

        helper = ROOT / "data" / "shanling-control-authorize"
        shebang = helper.read_text(encoding="utf-8").splitlines()[0]
        self.assertEqual(shebang, "#!/usr/bin/python3 -I")

    def test_policy_does_not_leak_the_graphical_session(self) -> None:
        """The helper is a console program; it must not keep DISPLAY.

        pkexec retains DISPLAY and XAUTHORITY only when allow_gui is set, a
        setting its own manual page discourages. The PolicyKit agent draws the
        authentication dialog, not this helper.
        """

        policy = (ROOT / "data" / "io.github.pryid.ShanlingControl.policy").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("allow_gui", policy)

    def test_policy_points_at_the_installed_helper(self) -> None:
        policy = (ROOT / "data" / "io.github.pryid.ShanlingControl.policy").read_text(
            encoding="utf-8"
        )
        self.assertIn("/usr/libexec/shanling-control-authorize", policy)
        self.assertIn("auth_admin_keep", policy)
        self.assertIn("<allow_any>no</allow_any>", policy)
        self.assertIn("<allow_inactive>no</allow_inactive>", policy)

    def test_policy_is_well_formed_xml(self) -> None:
        import xml.dom.minidom

        xml.dom.minidom.parse(
            str(ROOT / "data" / "io.github.pryid.ShanlingControl.policy")
        )


class DesktopAssetTests(unittest.TestCase):
    def test_all_data_files_exist(self) -> None:
        from shanling_control import APP_ID

        for name in (
            f"{APP_ID}.desktop",
            f"{APP_ID}.metainfo.xml",
            f"{APP_ID}.svg",
            f"{APP_ID}.policy",
            "70-shanling-control.rules",
            "shanling-control-authorize",
        ):
            self.assertTrue((ROOT / "data" / name).is_file(), name)

    def test_desktop_entry_launches_the_installed_binary(self) -> None:
        from shanling_control import APP_ID, APP_NAME

        text = (ROOT / "data" / f"{APP_ID}.desktop").read_text(encoding="utf-8")
        self.assertIn("Exec=shanling-control\n", text)
        self.assertIn(f"Icon={APP_ID}\n", text)
        self.assertIn(f"Name={APP_NAME}\n", text)

    def test_desktop_entry_declares_one_main_category(self) -> None:
        """Two main categories make the launcher appear twice in the menu."""

        from shanling_control import APP_ID

        text = (ROOT / "data" / f"{APP_ID}.desktop").read_text(encoding="utf-8")
        line = next(
            entry for entry in text.splitlines() if entry.startswith("Categories=")
        )
        entries = [e for e in line.split("=", 1)[1].split(";") if e]
        main = {
            "AudioVideo", "Audio", "Video", "Development", "Education", "Game",
            "Graphics", "Network", "Office", "Science", "Settings", "System",
            "Utility",
        }
        registered = {"AudioVideo", "Development", "Education", "Game", "Graphics",
                      "Network", "Office", "Science", "Settings", "System", "Utility"}
        self.assertEqual(
            len(registered.intersection(entries)),
            1,
            f"expected exactly one main category, got {sorted(registered.intersection(entries))}",
        )
        self.assertTrue(set(entries).issubset(main | {"HardwareSettings"}))

    def test_metainfo_declares_the_application_id_and_launchable(self) -> None:
        from shanling_control import APP_ID, APP_VERSION

        text = (ROOT / "data" / f"{APP_ID}.metainfo.xml").read_text(encoding="utf-8")
        self.assertIn(f"<id>{APP_ID}</id>", text)
        self.assertIn(f"{APP_ID}.desktop", text)
        self.assertIn(f'version="{APP_VERSION}"', text)

    def test_icon_is_well_formed_scalable_svg(self) -> None:
        import xml.dom.minidom

        from shanling_control import APP_ID

        path = ROOT / "data" / f"{APP_ID}.svg"
        document = xml.dom.minidom.parse(str(path))
        self.assertEqual(document.documentElement.tagName, "svg")
        self.assertTrue(document.documentElement.getAttribute("viewBox"))


class PyprojectTests(unittest.TestCase):
    def _pyproject(self) -> dict:
        import tomllib

        return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))

    def test_entry_point_targets_the_application_main(self) -> None:
        scripts = self._pyproject()["project"]["scripts"]
        self.assertEqual(scripts["shanling-control"], "shanling_control.app:main")

    def test_version_is_read_from_the_package(self) -> None:
        data = self._pyproject()
        self.assertIn("version", data["project"]["dynamic"])
        self.assertEqual(
            data["tool"]["setuptools"]["dynamic"]["version"]["attr"],
            "shanling_control.APP_VERSION",
        )

    def test_both_packages_are_declared(self) -> None:
        packages = self._pyproject()["tool"]["setuptools"]["packages"]
        self.assertIn("shanling_control", packages)
        self.assertIn("shanling_control.drivers", packages)

    def test_metadata_module_stays_import_cheap(self) -> None:
        source = (ROOT / "shanling_control" / "__init__.py").read_text(encoding="utf-8")
        for forbidden in ("import gi", "import usb", "from gi", "from usb"):
            self.assertNotIn(forbidden, source)


class SpecFileTests(unittest.TestCase):
    def _spec(self) -> str:
        return (ROOT / "shanling-control.spec").read_text(encoding="utf-8")

    def test_spec_version_matches_the_package(self) -> None:
        import re

        from shanling_control import APP_VERSION

        match = re.search(r"^Version:\s*(\S+)$", self._spec(), re.MULTILINE)
        self.assertIsNotNone(match, "the spec has no Version field")
        self.assertEqual(
            match.group(1),
            APP_VERSION,
            "bump Version in shanling-control.spec and APP_VERSION together",
        )

    def test_spec_installs_every_data_file(self) -> None:
        spec = self._spec()
        for fragment in (
            "%{_datadir}/applications/%{app_id}.desktop",
            "%{_metainfodir}/%{app_id}.metainfo.xml",
            "%{_datadir}/icons/hicolor/scalable/apps/%{app_id}.svg",
            "%{_datadir}/polkit-1/actions/%{app_id}.policy",
            "%{_udevrulesdir}/70-%{name}.rules",
            "%{_libexecdir}/%{name}-authorize",
        ):
            self.assertIn(fragment, spec, f"the spec never installs {fragment}")

    def test_spec_requires_what_the_generator_cannot_derive(self) -> None:
        """Only non-Python deps belong here.

        pyusb is declared in pyproject.toml, so %pyproject_buildrequires emits
        it automatically as python3.Xdist(pyusb); repeating it in the spec is
        the duplication rpmlint reports as python-leftover-require. PyGObject
        binds to the host GTK and is deliberately absent from pyproject, so it
        can only come from here.
        """

        spec = self._spec()
        for package in ("python3-gobject", "gtk4", "libadwaita", "acl", "polkit"):
            self.assertIn(f"Requires:       {package}", spec)
        self.assertNotIn("Requires:       python3-pyusb", spec)

    def test_pyusb_is_declared_where_the_generator_reads_it(self) -> None:
        import tomllib

        data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertTrue(
            any(d.startswith("pyusb") for d in data["project"]["dependencies"]),
            "dropping the spec Requires only works while pyproject declares pyusb",
        )

    def test_library_modules_carry_no_shebang(self) -> None:
        """A shebang on a non-executable module is an rpmlint error.

        These modules were top-level scripts before the package restructure;
        the interpreter line is a leftover and nothing executes them directly.
        """

        for module in sorted((ROOT / "shanling_control").rglob("*.py")):
            first = module.read_text(encoding="utf-8").splitlines()[:1]
            if first and first[0].startswith("#!"):
                self.fail(f"{module.relative_to(ROOT)} still carries a shebang")

    def test_spec_only_documents_files_that_exist(self) -> None:
        for line in self._spec().splitlines():
            if not line.startswith(("%doc ", "%license ")):
                continue
            for name in line.split()[1:]:
                self.assertTrue(
                    (ROOT / name).is_file(),
                    f"the spec ships {name}, which is not in the tree",
                )
