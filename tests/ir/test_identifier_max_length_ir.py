"""The IR records the length of an identifier column Protean sizes from its identity."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from protean import Aggregate, Command, Domain, Entity, Event, Projection
from protean.fields import Auto, Identifier, auto, field
from protean.ir.builder import IRBuilder

pytestmark = pytest.mark.no_test_domain


def _identifier_entry(
    name: str, members: dict[str, Any], config: dict[str, Any] | None = None
) -> dict[str, Any]:
    domain = Domain(name="Identities", config=config or {})
    try:
        if domain.config["identity_strategy"] == "function":
            domain._identity_function = lambda: "FN-1"
        annotations = members.pop("__annotations__", {})
        domain.register(
            type(
                "Account",
                (Aggregate,),
                {"__module__": __name__, "__annotations__": annotations, **members},
            )
        )
        domain.init(traverse=False)
        ir = IRBuilder(domain).build()
    finally:
        domain.close()

    (cluster,) = ir["clusters"].values()
    return cluster["aggregate"]["fields"][name]


def test_the_added_id_records_36_characters():
    entry = _identifier_entry("id", {"__annotations__": {"balance": int}, "balance": 0})

    assert entry["max_length"] == 36


def test_an_auto_str_identifier_records_36_characters():
    entry = _identifier_entry(
        "ref", {"__annotations__": {"ref": str}, "ref": auto(identifier=True)}
    )

    assert entry["max_length"] == 36


@pytest.mark.parametrize("factory", [Auto, Identifier])
def test_an_auto_or_identifier_field_records_36_characters(factory):
    entry = _identifier_entry("ref", {"ref": factory(identifier=True)})

    assert entry["max_length"] == 36


def test_an_entity_and_a_projection_added_id_record_36_characters():
    domain = Domain(name="Accounts")
    try:

        class Account(Aggregate, domain=domain):
            holders: list[Holder] = field(default_factory=list)

        class Holder(Entity, part_of=Account):
            name: str | None = None

        class Balance(Projection, domain=domain):
            total: int = 0

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()
    finally:
        domain.close()

    (cluster,) = ir["clusters"].values()
    (holder,) = cluster["entities"].values()
    (group,) = ir["projections"].values()
    assert holder["fields"]["id"]["max_length"] == 36
    assert group["projection"]["fields"]["id"]["max_length"] == 36


def test_a_declared_max_length_is_recorded_as_declared():
    entry = _identifier_entry(
        "sku",
        {
            "__annotations__": {"sku": str},
            "sku": field(identifier=True, max_length=13),
        },
    )

    assert entry["max_length"] == 13


def test_an_integer_identity_records_no_max_length():
    entry = _identifier_entry(
        "id",
        {"__annotations__": {"balance": int}, "balance": 0},
        config={"identity_type": "integer"},
    )

    assert "max_length" not in entry


def test_an_auto_identifier_on_the_function_strategy_records_no_max_length():
    entry = _identifier_entry(
        "ref",
        {"ref": Auto(identifier=True)},
        config={"identity_strategy": "function"},
    )

    assert "max_length" not in entry


def test_an_auto_uuid_identifier_records_no_max_length():
    entry = _identifier_entry(
        "ref",
        {"__annotations__": {"ref": uuid.UUID}, "ref": auto(identifier=True)},
        config={"identity_type": "uuid"},
    )

    assert "max_length" not in entry


def test_a_command_and_an_event_auto_identifier_record_no_max_length():
    domain = Domain(name="Messages")
    try:

        class Account(Aggregate, domain=domain):
            balance: int = 0

        class OpenAccount(Command, part_of=Account, domain=domain):
            ref: str = auto(identifier=True)

        class AccountOpened(Event, part_of=Account, domain=domain):
            ref: str = auto(identifier=True)

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()
    finally:
        domain.close()

    (cluster,) = ir["clusters"].values()
    message_entries = [
        message["fields"]["ref"]
        for kind in ("commands", "events")
        for message in cluster[kind].values()
    ]
    assert len(message_entries) == 2
    assert all("max_length" not in entry for entry in message_entries)
