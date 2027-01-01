"""The descriptor the mypy plugin gives a field that is annotated with a shared type."""

from typing import Any


class SharedField[Shared, Plain]:  # pragma: no cover
    """A field that reads as ``Shared`` and takes a ``Plain`` value.

    ``Plain`` is ``Shared`` with each shared type replaced by its base type. Only
    mypy uses this class. No element holds an instance of it at runtime.
    """

    def __get__(self, instance: object, owner: Any) -> Shared:
        raise NotImplementedError

    def __set__(self, instance: object, value: Plain) -> None:
        raise NotImplementedError
