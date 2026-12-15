import importlib.util
import sys
from pathlib import Path


def load(folder):
    name = f"runner_check_app_{folder}"
    spec = importlib.util.spec_from_file_location(
        name, Path(__file__).parent / folder / "domain.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


first = load("first")
second = load("second")
