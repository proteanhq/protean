"""Fixture: an upcaster declared in the class form keeps its class's type."""

from typing import Any

from protean import Upcaster
from protean.domain import Domain

domain = Domain(name="Strict")


class UpcastThingV1ToV2(
    Upcaster, event_type="ThingCreated", from_version=1, to_version=2, domain=domain
):
    def upcast(self, data: dict[str, Any]) -> dict[str, Any]:
        return data


class UpcastThingV2ToV3(Upcaster, domain=domain):
    def upcast(self, data: dict[str, Any]) -> dict[str, Any]:
        return data


reveal_type(UpcastThingV1ToV2())  # R: UpcastThingV1ToV2
reveal_type(UpcastThingV2ToV3().upcast({}))  # R: dict[str, Any]


class UpcastThingV3ToV4(Upcaster):
    def upcast(self, data: dict[str, Any]) -> dict[str, Any]:
        return data


# Registering a class directly, with options, keeps its type too.
registered = domain.upcaster(
    UpcastThingV3ToV4, event_type="ThingCreated", from_version=3, to_version=4
)
reveal_type(registered())  # R: UpcastThingV3ToV4
