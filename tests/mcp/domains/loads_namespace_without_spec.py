import sys
import sysconfig
from pathlib import Path
from types import ModuleType

name = "mcp_installed_no_spec_2860"
package = ModuleType(name)
package.__path__ = [str(Path(sysconfig.get_paths()["purelib"]) / name)]
sys.modules[name] = package
