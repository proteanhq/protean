"""The IR records the length of an identifier column Protean sizes from its identity."""

from __future__ import annotations

from typing import Any

import pytest

from protean import Aggregate, Domain
from protean.fields import Auto, auto, field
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
