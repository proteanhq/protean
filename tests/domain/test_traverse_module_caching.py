import importlib.util
import sys
from unittest.mock import MagicMock, patch

from protean.domain import Domain


# ``_traverse()`` registers a module in sys.modules before running it. Two
# modules that import each other then define their classes once.
class TestTraverseModuleCaching:
    def test_module_registered_in_sys_modules_before_execution(self, tmp_path):
        domain_file = tmp_path / "domain_file.py"
        domain_file.write_text(
            "from protean import Domain\ndomain = Domain(__file__)\n"
        )

        module_file = tmp_path / "elements.py"
        module_file.write_text("# Simple module\nVALUE = 42\n")

        domain = Domain(root_path=str(tmp_path), name="test_cache")

        execution_order: list[str] = []
        original_exec_module = None

        def tracking_exec_module(module):
            if module.__name__ in sys.modules:
                execution_order.append("registered_before_exec")
            else:
                execution_order.append("not_registered_before_exec")

            nonlocal original_exec_module
            if original_exec_module:
                original_exec_module(module)

        with patch.object(domain, "_is_domain_file", return_value=False):
            # The order is visible only inside exec_module, so the test wraps it.
            original_spec_from_file = importlib.util.spec_from_file_location

            def patched_spec_from_file(name, location, **kwargs):
                spec = original_spec_from_file(name, location, **kwargs)
                if spec and spec.loader:
                    nonlocal original_exec_module
                    original_exec_module = spec.loader.exec_module
                    spec.loader.exec_module = tracking_exec_module
                return spec

            with patch(
                "importlib.util.spec_from_file_location", patched_spec_from_file
            ):
                domain._traverse()

        for key in list(sys.modules.keys()):
            if ("test_cache" in key or "elements" in key) and key.startswith(
                tmp_path.name
            ):
                del sys.modules[key]

        if execution_order:
            assert all(
                entry == "registered_before_exec" for entry in execution_order
            ), "Module should be registered in sys.modules before exec_module runs"

    def test_module_not_executed_twice(self, tmp_path):
        domain_file = tmp_path / "domain_file.py"
        domain_file.write_text(
            "from protean import Domain\ndomain = Domain(__file__)\n"
        )

        module_file = tmp_path / "counter.py"
        module_file.write_text("LOAD_COUNT = 0\nLOAD_COUNT += 1\n")

        domain = Domain(root_path=str(tmp_path), name="test_no_reexec")

        fake_module_name = f"{tmp_path.name}.counter"
        fake_module = MagicMock()
        fake_module.__name__ = fake_module_name
        sys.modules[fake_module_name] = fake_module

        try:
            with patch.object(domain, "_is_domain_file", return_value=False):
                domain._traverse()

            assert sys.modules.get(fake_module_name) is fake_module
        finally:
            sys.modules.pop(fake_module_name, None)

            for key in list(sys.modules.keys()):
                if key.startswith(tmp_path.name):
                    del sys.modules[key]
