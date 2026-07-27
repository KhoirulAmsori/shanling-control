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
