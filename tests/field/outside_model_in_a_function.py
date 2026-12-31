"""Functions that declare a Pydantic model outside Protean and an aggregate that inherits its field."""

from __future__ import annotations

from types import SimpleNamespace

from pydantic import BaseModel

from protean import Aggregate


def late():
    class Outside(BaseModel):
        x: Count | None = None

    type Count = int
    Outside.model_rebuild()

    class Slot(Outside, Aggregate):
        label: str = "a"

    return SimpleNamespace(Slot=Slot)


def early():
    type Count = int

    class Outside(BaseModel):
        x: Count | None = None

    class Slot(Outside, Aggregate):
        label: str = "a"

    return SimpleNamespace(Slot=Slot)


def early_in_the_module():
    class Outside(BaseModel):
        x: ModuleCount | None = None

    class Slot(Outside, Aggregate):
        label: str = "a"

    return SimpleNamespace(Slot=Slot)


def early_generic():
    class Outside[T](BaseModel):
        x: dict[T, ModuleCount] | None = None

    class Slot(Outside[str], Aggregate):
        label: str = "a"

    return SimpleNamespace(Slot=Slot)


# This statement runs before any call of the functions above.
type ModuleCount = int
