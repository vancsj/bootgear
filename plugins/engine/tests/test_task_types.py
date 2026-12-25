import unittest

import yaml
from task_types_test_support import (
    MACHINES,
    OVERRIDE_NODES,
    OVERRIDES,
    PLUGIN_DIR,
    REPO_ROOT,
    Scratch,
    _load_yaml,
)


class StaticChecks(Scratch):
    def test_check_v_design_doc_has_no_impl_node(self):
        self.assertNotIn("impl", _load_yaml(MACHINES / "design-doc.yaml")["nodes"])

    def test_product_cutoff_and_triage_angles_have_one_shared_location(self):
        for rel in ("references/cutoff-product.yaml", "references/angles-triage.yaml"):
            matches = list((REPO_ROOT / "plugins").glob(f"*/{rel}"))
            self.assertEqual(matches, [PLUGIN_DIR / rel])
            self.assertTrue(yaml.safe_load(matches[0].read_text()))


    def test_d6_override_node_sets_are_the_expected_sets(self):
        for task_type, expected in OVERRIDE_NODES.items():
            with self.subTest(task_type=task_type):
                path = OVERRIDES / f"state-machine-{task_type}.yaml"
                self.assertEqual(set(_load_yaml(path)["nodes"]), expected)


if __name__ == "__main__":
    unittest.main()
