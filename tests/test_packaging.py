from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest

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
