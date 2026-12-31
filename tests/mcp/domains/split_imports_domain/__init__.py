from pathlib import Path

__path__.append(str(Path(__path__[0]).parent / f"{__name__}_second" / __name__))

from .domain import domain  # noqa: F401
