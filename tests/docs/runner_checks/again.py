# Loads ``good/domain.py`` a second time, under another module name.
import importlib.util
import pathlib
import sys

path = pathlib.Path(__file__).parent / "good" / "domain.py"
spec = importlib.util.spec_from_file_location("again_good", path)
module = importlib.util.module_from_spec(spec)
sys.modules["again_good"] = module
spec.loader.exec_module(module)
