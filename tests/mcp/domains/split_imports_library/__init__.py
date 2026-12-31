from pathlib import Path

import mcp_split_early_library_3150  # noqa: F401

__path__.append(str(Path(__path__[0]).parent / f"{__name__}_second" / __name__))
