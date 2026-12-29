# ruff: noqa: I001
from typing import Any

from protean.core.upcaster import BaseUpcaster

from app.values import DEFAULT


class Up(BaseUpcaster):
    def upcast(self, data: Any) -> Any:
        return DEFAULT
