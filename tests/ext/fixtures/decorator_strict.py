"""Fixture: the decorator and the kind call under ``mypy --strict``."""

from typing import Any

from pydantic import BaseModel

from protean import Upcaster
from protean.domain import Domain
from protean.fields import String

domain = Domain(name="Strict")


# The decorator rebuilds the class on its Protean base alone, so the class's
# own bases are dropped at runtime and for mypy.
class Greeter:
    def hello(self) -> str:
        return "hello"


@domain.aggregate
class Greeted(Greeter):
    name: str | None = String()


@domain.value_object
class Legacy(BaseModel):
    code: str = String(required=True)


Greeted().hello()  # E: attr-defined
reveal_type(Legacy(code="x").to_dict())  # R: dict[str, Any]


class UpcastThingV3ToV4(Upcaster):
    def upcast(self, data: dict[str, Any]) -> dict[str, Any]:
        return data


# Registering a class directly, with options, keeps its type.
registered = domain.upcaster(
    UpcastThingV3ToV4, event_type="ThingCreated", from_version=3, to_version=4
)
reveal_type(registered())  # R: UpcastThingV3ToV4
