"""Block the ``mcp`` SDK, then build the MCP registration.

The script prints ``sdk-free-ok`` when the registration imports and builds
without loading ``mcp``.
"""

import importlib.abc
import sys


class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name == "mcp" or name.startswith("mcp."):
            raise ImportError("mcp extra blocked for this test")


def main():
    sys.meta_path.insert(0, Block())
    # Imported after the blocker, so an ``mcp`` import it makes fails.
    from protean.mcp import mcp_registration

    assert mcp_registration() == {"command": "protean", "args": ["mcp"]}
    assert "mcp" not in sys.modules
    print("sdk-free-ok")


if __name__ == "__main__":
    main()
