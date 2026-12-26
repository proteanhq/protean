import sys


class ExitingFinder:
    def find_spec(self, name, path=None, target=None):
        if name == "mcp_exits_2860":
            sys.exit(7)


sys.meta_path.insert(0, ExitingFinder())
