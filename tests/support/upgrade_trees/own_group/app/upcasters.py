from typing import Any

from protean.core.upcaster import BaseUpcaster


class Up(BaseUpcaster):
    def upcast(self, data: Any) -> Any:
        return data
