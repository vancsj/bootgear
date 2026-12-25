import unittest

from task_types_test_support import (
    MACHINES,
    Scratch,
    _load_yaml,
)


class StaticChecks(Scratch):
    def test_check_v_design_doc_has_no_impl_node(self):
        self.assertNotIn("impl", _load_yaml(MACHINES / "design-doc.yaml")["nodes"])


if __name__ == "__main__":
    unittest.main()
