"""A change to a ``Dict`` or ``List`` field's value type breaks old payloads.

The field's ``type`` stays ``Dict`` or ``List`` on both sides, so the change
shows up only in the IR's ``content_type``, and in ``content_types`` when the
field holds a union. Every difference in either one breaks.
"""

from __future__ import annotations

import copy
import datetime
import decimal
import json
import uuid
from collections.abc import Callable
from enum import Enum
from types import SimpleNamespace
from typing import Annotated, Any, Literal

import pytest
from pydantic import BaseModel, Field
from typer.testing import CliRunner

from protean import Aggregate, Domain, Event, ValueObject
from protean.cli import app
from protean.fields import Dict, field
from protean.ir.builder import IRBuilder
from protean.ir.diff import (
    _field_change_detail,
    _field_change_kind,
    classify_changes,
    diff_ir,
)
from protean.ir.generators.schema_writer import write_schemas
from tests.ir.support.type_namespace import field_namespace

pytestmark = pytest.mark.no_test_domain

PRICE_FQN = "shop.Price"
EVENT_FQN = "shop.Repriced"
EVENT_TYPE = "Shop.Repriced.v1"

runner = CliRunner()

# A field factory takes the domain's value objects by name, so a field can name a
# value object registered on the same domain. It returns the annotation of the field,
# or an ``(annotation, value)`` pair.
FieldFactory = Callable[[SimpleNamespace], Any]


class Grade(Enum):
    GOLD = "a"
    UNGRADED = None


class Level(Enum):
    UNSET = None
    FIRST = 1


class PlainGrade(Enum):
    GOLD = "a"


class OnlyNone(Enum):
    UNSET = None


class Payload(Enum):
    BASIC = {"size": 1}


class OptionalPayload(Enum):
    BASIC = {"size": 1}
    UNSET = None


type NoneAlias = Literal[None]  # noqa: PYI061 - the form under test


def _build(published: bool = True, **fields: FieldFactory) -> dict[str, Any]:
    """Build a domain whose ``Price`` aggregate and ``Repriced`` event hold *fields*."""
    domain = Domain(name="Shop")
    try:
        value_objects = SimpleNamespace(
            **{
                name: type(
                    name,
                    (ValueObject,),
                    {
                        "__module__": "shop",
                        **field_namespace({"amount": (float | None, None)}),
                    },
                )
                for name in ("TierPrice", "Band")
            }
        )
        for value_object in vars(value_objects).values():
            domain.register(value_object)
        price = type(
            "Price",
            (Aggregate,),
            {
                "__module__": "shop",
                **field_namespace(
                    {
                        "name": (str | None, None),
                        **{name: make(value_objects) for name, make in fields.items()},
                    }
                ),
            },
        )
        domain.register(price)
        repriced = type(
            "Repriced",
            (Event,),
            {
                "__module__": "shop",
                **field_namespace(
                    {name: make(value_objects) for name, make in fields.items()}
                ),
            },
            part_of=price,
            published=published,
        )
        domain.register(repriced)
        domain.init(traverse=False)
        return IRBuilder(domain).build()
    finally:
        domain.close()


def _build_union(**fields: Any) -> dict[str, Any]:
    """Build a domain whose ``Price`` and published ``Repriced`` inherit *fields* from a Pydantic model."""
    # Protean refuses a union item type in an annotation on the element itself.
    base = type(
        "PriceBase", (BaseModel,), {"__module__": "shop", **field_namespace(fields)}
    )
    domain = Domain(name="Shop")
    try:
        price = type("Price", (base, Aggregate), {"__module__": "shop"})
        domain.register(price)
        repriced = type(
            "Repriced",
            (base, Event),
            {"__module__": "shop"},
            part_of=price,
            published=True,
        )
        domain.register(repriced)
        domain.init(traverse=False)
        return IRBuilder(domain).build()
    finally:
        domain.close()


def _tiers_entries(ir: dict[str, Any], name: str = "tiers") -> list[dict[str, Any]]:
    """Return the entry of field *name* on the aggregate, the event and the event's contract."""
    cluster = ir["clusters"][PRICE_FQN]
    return [
        cluster["aggregate"]["fields"][name],
        cluster["events"][EVENT_FQN]["fields"][name],
        ir["contracts"]["events"][0]["fields"][name],
    ]


def _as_older_ir(
    ir: dict[str, Any], content_type: str | None, name: str = "tiers"
) -> dict[str, Any]:
    """Return a copy of *ir* as an IR older than v0.5.0, with *content_type* on field *name*."""
    ir = {**copy.deepcopy(ir), "ir_version": "0.3.0"}
    for entry in _tiers_entries(ir, name):
        entry.pop("content_types", None)
        entry.pop("content_type")
        if content_type is not None:
            entry["content_type"] = content_type
    return ir


def _breaks(left: dict[str, Any], right: dict[str, Any], fqn: str = PRICE_FQN):
    report = classify_changes(diff_ir(left, right), left, right)
    return [
        (c.change_type, c.field_name, c.message)
        for c in report.breaking_changes
        if c.element_fqn == fqn
    ]


def _safe_fields(
    left: dict[str, Any], right: dict[str, Any], fqn: str = PRICE_FQN
) -> list[str]:
    report = classify_changes(diff_ir(left, right), left, right)
    return [c.message for c in report.safe_changes if c.element_fqn == fqn]


def _contract_breaks(left: dict[str, Any], right: dict[str, Any]):
    return diff_ir(left, right).get("contracts", {}).get("breaking_changes", [])


def untyped_dict(_vos: SimpleNamespace) -> Any:
    return (dict[str, Any] | list[Any], field(default_factory=dict))


def dict_function(_vos: SimpleNamespace) -> Any:
    return Dict()


def tier_dict(vos: SimpleNamespace) -> Any:
    return (dict[str, vos.TierPrice], field(default_factory=dict))


def band_dict(vos: SimpleNamespace) -> Any:
    return (dict[str, vos.Band], field(default_factory=dict))


def string_list(_vos: SimpleNamespace) -> Any:
    return (list[str], field(default_factory=list))


def integer_list(_vos: SimpleNamespace) -> Any:
    return (list[int], field(default_factory=list))


def _message(left: str, right: str, element: str = "AGGREGATE") -> str:
    fqn = PRICE_FQN if element == "AGGREGATE" else EVENT_FQN
    return (
        f"Field 'tiers' value type changed from '{left}' to '{right}' in "
        f"{element} '{fqn}'"
    )


class TestTheIRCarriesTheValueType:
    def test_a_typed_dict_names_its_value_object(self):
        field = _build(tiers=tier_dict)["clusters"][PRICE_FQN]["aggregate"]["fields"][
            "tiers"
        ]

        assert (field["kind"], field["content_type"]) == (
            "value_object_dict",
            "TierPrice",
        )
        assert "type" not in field

    def test_an_untyped_dict_records_any_as_its_value_type(self):
        field = _build(tiers=untyped_dict)["clusters"][PRICE_FQN]["aggregate"][
            "fields"
        ]["tiers"]

        assert (field["type"], field["content_type"]) == ("Dict", "Any")

    def test_a_dict_function_with_no_value_type_records_none(self):
        field = _build(tiers=dict_function)["clusters"][PRICE_FQN]["aggregate"][
            "fields"
        ]["tiers"]

        assert field["type"] == "Dict"
        assert "content_type" not in field


class TestValueTypeChangesAreBreaking:
    @pytest.mark.parametrize(
        ("left_field", "right_field", "left_name", "right_name"),
        [
            (untyped_dict, tier_dict, "Any", "TierPrice"),
            (tier_dict, band_dict, "TierPrice", "Band"),
            (tier_dict, untyped_dict, "TierPrice", "Any"),
            (dict_function, tier_dict, "unset", "TierPrice"),
            (tier_dict, dict_function, "TierPrice", "unset"),
            (string_list, integer_list, "String", "Integer"),
            (integer_list, string_list, "Integer", "String"),
        ],
        ids=[
            "dict-value-type-added",
            "dict-value-type-changed",
            "dict-value-type-removed",
            "dict-function-value-type-added",
            "dict-function-value-type-removed",
            "list-content-type-changed",
            "list-content-type-changed-back",
        ],
    )
    def test_the_report_lists_one_field_type_changed(
        self, left_field, right_field, left_name, right_name
    ):
        left, right = _build(tiers=left_field), _build(tiers=right_field)

        assert _breaks(left, right) == [
            ("field_type_changed", "tiers", _message(left_name, right_name))
        ]
        assert not any("tiers" in message for message in _safe_fields(left, right))

    @pytest.mark.parametrize(
        ("left_type", "right_type"),
        [(None, "String"), ("String", None), ("String", "Integer")],
        ids=["list-content-type-added", "list-content-type-removed", "changed"],
    )
    def test_a_list_content_type_delta_in_the_ir_is_breaking(
        self, left_type, right_type
    ):
        # A list field always emits a content type, so an IR without one comes
        # from a hand-written or older snapshot. Edit the IR to cover it.
        left, right = _build(tiers=string_list), _build(tiers=string_list)
        for ir, value in ((left, left_type), (right, right_type)):
            field = ir["clusters"][PRICE_FQN]["aggregate"]["fields"]["tiers"]
            if value is None:
                field.pop("content_type")
            else:
                field["content_type"] = value

        shown = {None: "unset"}
        assert _breaks(left, right) == [
            (
                "field_type_changed",
                "tiers",
                _message(
                    shown.get(left_type, left_type), shown.get(right_type, right_type)
                ),
            )
        ]

    def test_a_type_change_reports_the_type_not_the_value_type(self):
        left = _build(tiers=string_list)
        right = _build(tiers=lambda _vos: (str | None, None))

        assert _breaks(left, right) == [
            (
                "field_type_changed",
                "tiers",
                (
                    "Field 'tiers' type changed from 'List' to 'String' in "
                    f"AGGREGATE '{PRICE_FQN}'"
                ),
            )
        ]

    def test_a_value_object_dict_to_list_reports_the_collection_type(self):
        left = _build(tiers=tier_dict)
        right = _build(
            tiers=lambda vos: (list[vos.TierPrice], field(default_factory=list))
        )

        assert _breaks(left, right) == [
            (
                "field_type_changed",
                "tiers",
                (
                    "Field 'tiers' type changed from 'Dict' to 'List' in "
                    f"AGGREGATE '{PRICE_FQN}'"
                ),
            )
        ]


class TestUnchangedValueTypesAreNotReported:
    def test_a_same_value_type_with_another_change_gives_no_entry(self):
        left = _build(tiers=tier_dict)
        right = _build(
            tiers=lambda vos: (
                dict[str, vos.TierPrice],
                field(description="Tier prices", default_factory=dict),
            )
        )

        assert diff_ir(left, right)["summary"]["has_changes"] is True
        assert _breaks(left, right) == []
        assert _contract_breaks(left, right) == []

    def test_a_baseline_without_the_dict_target_is_not_a_break(self):
        # An IR written before the dict ``target`` key existed shows the
        # field as changed once, and the change is not breaking.
        left, right = _build(tiers=tier_dict), _build(tiers=tier_dict)
        cluster = left["clusters"][PRICE_FQN]
        del cluster["aggregate"]["fields"]["tiers"]["target"]
        del cluster["events"][EVENT_FQN]["fields"]["tiers"]["target"]
        del left["contracts"]["events"][0]["fields"]["tiers"]["target"]

        fields = diff_ir(left, right)["clusters"]["changed"][PRICE_FQN]["aggregate"]
        assert fields["fields"]["changed"]["tiers"] == {
            "target": {"left": None, "right": "shop.TierPrice"}
        }
        assert _breaks(left, right) == []
        assert _breaks(left, right, fqn=EVENT_FQN) == []
        assert _contract_breaks(left, right) == []

    def test_a_list_of_decimal_with_the_same_content_type_gives_no_entry(self):
        left = _build(
            tiers=lambda _vos: (list[decimal.Decimal], field(default_factory=list))
        )
        right = _build(
            tiers=lambda _vos: (
                list[decimal.Decimal],
                field(description="Prices", default_factory=list),
            )
        )

        assert _breaks(left, right) == []

    def test_optional_to_union_is_a_break(self):
        # Before Python 3.14, ``Optional[int]`` records ``Optional`` and
        # ``Union[int, str]`` records ``Union``. The names alone cannot tell
        # that change from the same ``Optional[int]`` built on 3.14, so the
        # check reports it.
        left, right = _build(tiers=string_list), _build(tiers=string_list)
        for ir, value in ((left, "Optional"), (right, "Union")):
            cluster = ir["clusters"][PRICE_FQN]
            cluster["aggregate"]["fields"]["tiers"]["content_type"] = value
            cluster["events"][EVENT_FQN]["fields"]["tiers"]["content_type"] = value
            ir["contracts"]["events"][0]["fields"]["tiers"]["content_type"] = value

        assert [b[2] for b in _breaks(left, right)] == [
            (
                "Field 'tiers' value type changed from 'Optional' to 'Union' "
                f"in AGGREGATE '{PRICE_FQN}'"
            )
        ]
        assert len(_breaks(left, right, fqn=EVENT_FQN)) == 1
        assert len(_contract_breaks(left, right)) == 1

    def test_decimal_precision_rules_are_unchanged(self):
        left = _build(
            amount=lambda _vos: (
                decimal.Decimal | None,
                field(precision=10, scale=2, default=None),
            )
        )
        widened = _build(
            amount=lambda _vos: (
                decimal.Decimal | None,
                field(precision=19, scale=2, default=None),
            )
        )
        rescaled = _build(
            amount=lambda _vos: (
                decimal.Decimal | None,
                field(precision=10, scale=4, default=None),
            )
        )

        assert _breaks(left, widened) == []
        assert [b[2] for b in _breaks(left, rescaled)] == [
            (
                "Field 'amount' Decimal shape changed (scale from 2 to 4) in "
                f"AGGREGATE '{PRICE_FQN}'"
            )
        ]


class TestPublishedEvents:
    @pytest.mark.parametrize(
        ("left_field", "left_name"), [(untyped_dict, "Any"), (dict_function, "unset")]
    )
    def test_diff_ir_lists_a_contract_field_type_changed(self, left_field, left_name):
        left, right = _build(tiers=left_field), _build(tiers=tier_dict)

        assert _contract_breaks(left, right) == [
            {
                "type": "contract_field_type_changed",
                "fqn": EVENT_FQN,
                "field": "tiers",
                "left": "Dict",
                "right": "Dict",
                "message": (
                    f"Field 'tiers' value type changed from '{left_name}' to "
                    f"'TierPrice' in published event '{EVENT_TYPE}'"
                ),
            }
        ]
        assert _breaks(left, right, EVENT_FQN) == [
            ("field_type_changed", "tiers", _message(left_name, "TierPrice", "EVENT"))
        ]

    def test_an_internal_event_has_no_contract_entry(self):
        left = _build(published=False, tiers=untyped_dict)
        right = _build(published=False, tiers=tier_dict)

        assert _contract_breaks(left, right) == []
        assert [b[1] for b in _breaks(left, right, EVENT_FQN)] == ["tiers"]


class TestRenames:
    @pytest.mark.parametrize(
        ("left_field", "left_name"), [(untyped_dict, "Any"), (dict_function, "unset")]
    )
    def test_a_rename_with_a_value_type_change_is_breaking(self, left_field, left_name):
        left = _build(tiers=left_field)
        right = _build(
            tier_prices=lambda vos: (
                dict[str, vos.TierPrice],
                field(renamed_from="tiers", default_factory=dict),
            )
        )

        assert _breaks(left, right, EVENT_FQN) == [
            (
                "field_type_changed",
                "tiers",
                (
                    "Field 'tiers' renamed to 'tier_prices' with a value type change "
                    f"from '{left_name}' to 'TierPrice' in EVENT '{EVENT_FQN}'"
                ),
            )
        ]
        assert _safe_fields(left, right, EVENT_FQN) == []
        # The aggregate is saved by its stored names, so its column moved too.
        assert [(kind, field) for kind, field, _ in _breaks(left, right)] == [
            ("field_type_changed", "tiers"),
            ("stored_name_changed", "tiers"),
        ]
        assert _safe_fields(left, right) == []

        result = diff_ir(left, right)
        assert result["contracts"]["breaking_changes"] == [
            {
                "type": "contract_field_type_changed",
                "fqn": EVENT_FQN,
                "field": "tiers",
                "renamed_to": "tier_prices",
                "left": "Dict",
                "right": "Dict",
                "message": (
                    "Field 'tiers' renamed to 'tier_prices' with a value type "
                    f"change from '{left_name}' to 'TierPrice' in published event "
                    f"'{EVENT_TYPE}'"
                ),
            }
        ]
        assert result["contracts"].get("renamed_fields", []) == []

    def test_a_rename_with_the_same_value_type_stays_a_rename(self):
        left = _build(tiers=tier_dict)
        right = _build(
            tier_prices=lambda vos: (
                dict[str, vos.TierPrice],
                field(renamed_from="tiers", default_factory=dict),
            )
        )

        assert _breaks(left, right, EVENT_FQN) == []
        assert _safe_fields(left, right, EVENT_FQN) == [
            f"Field 'tiers' renamed to 'tier_prices' in EVENT '{EVENT_FQN}'"
        ]
        result = diff_ir(left, right)
        assert result["contracts"].get("breaking_changes", []) == []
        assert [r["type"] for r in result["contracts"]["renamed_fields"]] == [
            "contract_field_renamed"
        ]


class TestUnionValueTypes:
    @pytest.mark.parametrize(
        ("left_type", "right_type", "left_name", "right_name"),
        [
            (dict[str, int | str], dict[str, int], "Integer | String", "Integer"),
            (
                dict[str, int | str],
                dict[str, int | bool],
                "Integer | String",
                "Integer | Boolean",
            ),
            (
                dict[str, int | str],
                dict[str, str | int],
                "Integer | String",
                "String | Integer",
            ),
            (dict[str, int], dict[str, int | str], "Integer", "Integer | String"),
            (
                dict[str, str | uuid.UUID | int | float | datetime.date | bool],
                dict[str, str],
                "String | Boolean | Date | Float | Integer | UUID",
                "String",
            ),
            (list[int | str], list[int], "Integer | String", "Integer"),
            (set[int | str], set[int], "Integer | String", "Integer"),
        ],
        ids=[
            "narrowed",
            "one-type-replaced",
            "reordered",
            "widened",
            "other-types-sorted",
            "list",
            "set",
        ],
    )
    def test_a_changed_union_breaks_in_both_lists(
        self, left_type, right_type, left_name, right_name
    ):
        left, right = _build_union(tiers=left_type), _build_union(tiers=right_type)

        assert _breaks(left, right) == [
            ("field_type_changed", "tiers", _message(left_name, right_name))
        ]
        assert _breaks(left, right, EVENT_FQN) == [
            ("field_type_changed", "tiers", _message(left_name, right_name, "EVENT"))
        ]
        assert [
            (c["type"], c["field"], c["message"]) for c in _contract_breaks(left, right)
        ] == [
            (
                "contract_field_type_changed",
                "tiers",
                (
                    f"Field 'tiers' value type changed from '{left_name}' to "
                    f"'{right_name}' in published event '{EVENT_TYPE}'"
                ),
            )
        ]

    def test_an_unchanged_union_gives_no_entry(self):
        left = _build_union(tiers=dict[str, int | str])
        right = _build_union(tiers=(dict[str, int | str], Field(description="Tiers")))

        for old, new in zip(_tiers_entries(left), _tiers_entries(right), strict=True):
            assert old["content_types"] == new["content_types"] == ["Integer", "String"]
            assert old != new
        assert _breaks(left, right) == []
        assert _breaks(left, right, EVENT_FQN) == []
        assert _contract_breaks(left, right) == []

    def test_a_reorder_that_keeps_the_first_type_gives_no_entry(self):
        left = _build_union(tiers=dict[str, int | str | float])
        right = _build_union(tiers=dict[str, int | float | str])

        for old, new in zip(_tiers_entries(left), _tiers_entries(right), strict=True):
            assert old["content_type"] == new["content_type"] == "Integer"
            assert old["content_types"] == ["Float", "Integer", "String"]
            assert new["content_types"] == ["Float", "Integer", "String"]
        assert _breaks(left, right) == []
        assert _breaks(left, right, EVENT_FQN) == []
        assert _contract_breaks(left, right) == []

    @pytest.mark.parametrize(
        "item",
        [Literal["a", None], Literal[None, "a"]],  # noqa: PYI061 - the forms under test
        ids=["none-last", "none-first"],
    )
    def test_none_in_a_literal_is_no_value_type(self, item):
        listed = _build_union(tiers=list[item])
        joined = _build_union(tiers=list[Literal["a"] | None])
        refused = _build_union(tiers=list[Literal["a"]])

        for entry in _tiers_entries(listed):
            assert entry["content_type"] == "String"
            assert entry["content_nullable"] is True
            assert "content_types" not in entry
        assert _tiers_entries(listed) == _tiers_entries(joined)
        assert _breaks(refused, listed) == []
        assert _contract_breaks(refused, listed) == []
        assert [b[0] for b in _breaks(listed, refused)] == ["field_made_non_nullable"]

    @pytest.mark.parametrize(
        "only_none",
        [
            Literal[None],  # noqa: PYI061 - the form under test
            Annotated[Literal[None], "note"],  # noqa: PYI061 - the form under test
            NoneAlias,
            OnlyNone,
        ],
        ids=["literal", "annotated", "alias", "enum"],
    )
    @pytest.mark.parametrize("none_first", [True, False])
    def test_a_union_member_that_holds_only_none_is_no_value_type(
        self, only_none, none_first
    ):
        item = only_none | int if none_first else int | only_none
        listed = _build_union(tiers=list[item], level=item)
        joined = _build_union(tiers=list[int | None], level=int | None)

        for entry in _tiers_entries(listed):
            assert entry["content_type"] == "Integer"
        for entry in _tiers_entries(listed, "level"):
            assert entry["type"] == "Integer"
        assert _tiers_entries(listed) == _tiers_entries(joined)
        assert _tiers_entries(listed, "level") == _tiers_entries(joined, "level")
        assert _breaks(listed, joined) == []
        assert _contract_breaks(listed, joined) == []

    @pytest.mark.parametrize(
        ("enum_cls", "accepts_none"), [(Payload, False), (OptionalPayload, True)]
    )
    def test_a_union_with_an_enum_of_dict_values_builds(self, enum_cls, accepts_none):
        ir = _build_union(tiers=list[str | enum_cls], level=str | enum_cls)

        for entry in _tiers_entries(ir):
            assert entry["content_type"] == "String"
            assert entry.get("content_nullable", False) is accepts_none
        for entry in _tiers_entries(ir, "level"):
            assert entry["type"] == "String"
            assert entry.get("nullable", False) is accepts_none

    def test_a_falsy_literal_value_is_a_value_type(self):
        ir = _build_union(tiers=list[Literal[0, "a"]])

        for entry in _tiers_entries(ir):
            assert entry["content_type"] == "Integer"
            assert entry["content_types"] == ["Integer", "String"]
            assert "content_nullable" not in entry

    @pytest.mark.parametrize(
        ("enum_cls", "content_type"), [(Grade, "String"), (Level, "Integer")]
    )
    def test_a_none_enum_value_is_no_value_type(self, enum_cls, content_type):
        ir = _build_union(tiers=list[enum_cls])

        for entry in _tiers_entries(ir):
            assert entry["content_type"] == content_type
            assert entry["content_nullable"] is True
            assert "content_types" not in entry

    def test_an_enum_with_a_none_value_compares_as_an_optional_enum(self):
        listed = _build_union(tiers=list[Grade])
        joined = _build_union(tiers=list[PlainGrade | None])
        refused = _build_union(tiers=list[PlainGrade])

        assert _tiers_entries(listed) != _tiers_entries(joined)
        assert _breaks(listed, joined) == []
        assert _breaks(listed, joined, EVENT_FQN) == []
        assert _contract_breaks(listed, joined) == []
        assert [b[0] for b in _breaks(listed, refused)] == ["field_made_non_nullable"]

    @pytest.mark.parametrize(
        ("accepts", "refuses", "ir_type"),
        [
            (Literal["a", None], Literal["a"], "String"),  # noqa: PYI061 - the form under test
            (Grade, PlainGrade, "String"),
            (Level, int, "Integer"),
        ],
        ids=["literal", "enum", "enum-none-first"],
    )
    def test_a_scalar_that_lists_none_is_nullable(self, accepts, refuses, ir_type):
        left, right = _build_union(tiers=accepts), _build_union(tiers=refuses)

        for old, new in zip(_tiers_entries(left), _tiers_entries(right), strict=True):
            assert (old["type"], old["nullable"]) == (ir_type, True)
            assert "nullable" not in new
        # The Enum also loses a choice, which the check reports as its own break.
        assert "field_made_non_nullable" in [b[0] for b in _breaks(left, right)]
        assert "contract_field_made_non_nullable" in [
            c["type"] for c in _contract_breaks(left, right)
        ]

    def test_a_dict_whose_values_are_all_none_is_not_nullable(self):
        for entry in _tiers_entries(_build_union(tiers=dict[str, None])):
            assert entry["type"] == "Dict"
            assert "nullable" not in entry

    @pytest.mark.parametrize(
        "item",
        [Literal["a", None], Grade],  # noqa: PYI061 - the form under test
        ids=["literal", "enum"],
    )
    def test_protobuf_refuses_an_item_type_that_lists_none(self, item, tmp_path):
        ir = _build_union(tiers=list[item])

        with pytest.raises(ValueError) as exc:
            write_schemas(ir, tmp_path, fmt="protobuf")
        assert str(exc.value).endswith(
            "accepts None as an item, and Protobuf cannot carry a None item. "
            "Remove None from the item type."
        )

    def test_a_value_type_written_as_a_number_is_a_break(self):
        left = _build_union(tiers=dict[str, int])
        right = copy.deepcopy(left)
        for entry in _tiers_entries(left):
            entry["content_type"] = 5

        assert _breaks(left, right) == [
            ("field_type_changed", "tiers", _message("5", "Integer"))
        ]
        assert len(_contract_breaks(left, right)) == 1

    @pytest.mark.parametrize(
        ("union", "narrowed"),
        [
            pytest.param(dict[str, int | str], dict[str, int], id="dict"),
            pytest.param(list[int | str], list[int], id="list"),
            pytest.param(set[int | str], set[int], id="set"),
        ],
    )
    def test_a_rename_that_narrows_the_union_is_breaking(self, union, narrowed):
        left = _build_union(tiers=union)
        right = _build_union(
            tier_prices=(
                narrowed,
                Field(json_schema_extra={"_renamed_from": ["tiers"]}),
            )
        )

        detail = (
            "Field 'tiers' renamed to 'tier_prices' with a value type change from "
            "'Integer | String' to 'Integer'"
        )
        assert _breaks(left, right, EVENT_FQN) == [
            ("field_type_changed", "tiers", f"{detail} in EVENT '{EVENT_FQN}'")
        ]
        assert [c["message"] for c in _contract_breaks(left, right)] == [
            f"{detail} in published event '{EVENT_TYPE}'"
        ]


class TestUnionValueTypesAgainstAnOlderIR:
    """An IR older than v0.5.0 has no ``content_types``, and each IR compares as recorded."""

    @pytest.mark.parametrize("older_side", ["left", "right"])
    @pytest.mark.parametrize(
        ("content_type", "shown"),
        [
            ("Integer", "Integer"),
            ("String", "String"),
            ("Union", "Union"),
            (None, "unset"),
        ],
    )
    def test_a_union_breaks_and_the_message_names_the_types_each_ir_records(
        self, older_side, content_type, shown
    ):
        newer = _build_union(tiers=dict[str, int | str])
        older = _as_older_ir(newer, content_type)
        if older_side == "left":
            left, right, names = older, newer, (shown, "Integer | String")
        else:
            left, right, names = newer, older, ("Integer | String", shown)

        assert _breaks(left, right) == [
            ("field_type_changed", "tiers", _message(*names))
        ]
        assert _breaks(left, right, EVENT_FQN) == [
            ("field_type_changed", "tiers", _message(*names, "EVENT"))
        ]
        assert [c["message"] for c in _contract_breaks(left, right)] == [
            (
                f"Field 'tiers' value type changed from '{names[0]}' to "
                f"'{names[1]}' in published event '{EVENT_TYPE}'"
            )
        ]

    @pytest.mark.parametrize("older_side", ["left", "right"])
    def test_an_unchanged_single_value_type_gives_no_entry(self, older_side):
        newer = _build_union(tiers=(dict[str, int], Field(description="Tiers")))
        older = _as_older_ir(_build_union(tiers=dict[str, int]), "Integer")
        left, right = (older, newer) if older_side == "left" else (newer, older)

        assert _tiers_entries(left) != _tiers_entries(right)
        assert _breaks(left, right) == []
        assert _breaks(left, right, EVENT_FQN) == []
        assert _contract_breaks(left, right) == []

    @pytest.mark.parametrize("older_side", ["left", "right"])
    def test_a_renamed_union_breaks(self, older_side):
        left = _build_union(tiers=dict[str, int | str])
        right = _build_union(
            tier_prices=(
                dict[str, int | str],
                Field(json_schema_extra={"_renamed_from": ["tiers"]}),
            )
        )
        if older_side == "left":
            left = _as_older_ir(left, "Integer")
            change = "from 'Integer' to 'Integer | String'"
        else:
            right = _as_older_ir(right, "Integer", "tier_prices")
            change = "from 'Integer | String' to 'Integer'"

        detail = (
            f"Field 'tiers' renamed to 'tier_prices' with a value type change {change}"
        )
        assert _breaks(left, right, EVENT_FQN) == [
            ("field_type_changed", "tiers", f"{detail} in EVENT '{EVENT_FQN}'")
        ]
        assert [c["message"] for c in _contract_breaks(left, right)] == [
            f"{detail} in published event '{EVENT_TYPE}'"
        ]


class TestIrDiffCommand:
    def _invoke(self, tmp_path, left, right, *extra: str):
        left_path, right_path = tmp_path / "left.json", tmp_path / "right.json"
        left_path.write_text(json.dumps(left), encoding="utf-8")
        right_path.write_text(json.dumps(right), encoding="utf-8")
        return runner.invoke(
            app, ["ir", "diff", "-l", str(left_path), "-r", str(right_path), *extra]
        )

    def test_typing_an_internal_events_dict_value_exits_1(self, tmp_path):
        # No published event, so no contract break: only the report can give 1.
        result = self._invoke(
            tmp_path,
            _build(published=False, tiers=untyped_dict),
            _build(published=False, tiers=tier_dict),
        )

        assert result.exit_code == 1, result.output

    def test_the_json_report_lists_the_break(self, tmp_path):
        result = self._invoke(
            tmp_path,
            _build(published=False, tiers=untyped_dict),
            _build(published=False, tiers=tier_dict),
            "--format",
            "json",
        )

        assert result.exit_code == 1, result.output
        compatibility = json.loads(result.output)["compatibility"]
        breaks = sorted(
            (c["change_type"], c["element_fqn"], c["field_name"])
            for c in compatibility["breaking_changes"]
        )
        # On the left no cluster holds TierPrice, so the IR lists it in the
        # top-level value_objects section. Typing the dict moves it into Price's cluster,
        # which reads as removed from the section and added to the cluster.
        assert breaks == [
            ("element_removed", "shop.TierPrice", None),
            ("field_type_changed", PRICE_FQN, "tiers"),
            ("field_type_changed", EVENT_FQN, "tiers"),
        ]
        assert not any(
            c.get("field_name") == "tiers" for c in compatibility["safe_changes"]
        )

    def test_typing_a_dict_value_exits_1_and_prints_each_break_once(self, tmp_path):
        result = self._invoke(
            tmp_path, _build(tiers=untyped_dict), _build(tiers=tier_dict)
        )

        assert result.exit_code == 1, result.output
        # The Avro verdict after the list repeats the messages, so count only
        # inside the "Breaking Changes" list.
        flat = " ".join(result.output.split())
        start = flat.index("Breaking Changes (")
        end = flat.find("Avro compatibility", start)
        breaking = flat[start:] if end == -1 else flat[start:end]
        assert breaking.count(_message("Any", "TierPrice")) == 1
        assert breaking.count("value type changed from 'Any' to 'TierPrice'") == 2

    def test_the_same_value_type_exits_3(self, tmp_path):
        result = self._invoke(
            tmp_path,
            _build(published=False, tiers=tier_dict),
            _build(
                published=False,
                tiers=lambda vos: (
                    dict[str, vos.TierPrice],
                    field(description="Tiers", default_factory=dict),
                ),
            ),
        )

        assert result.exit_code == 3, result.output


class TestUntypedKinds:
    def test_a_value_object_list_to_has_many_names_the_kind(self):
        left = {"kind": "value_object_list", "target": "shop.Tier"}
        right = {"kind": "has_many", "target": "shop.Tier"}

        change = _field_change_kind(left, right)
        assert _field_change_detail(change, left, right) == (
            "type changed from 'List' to 'has_many'"
        )

    def test_a_value_object_to_has_one_is_a_type_change(self):
        left = {"kind": "value_object", "target": "shop.Tier"}
        right = {"kind": "has_one", "target": "shop.Tier"}

        change = _field_change_kind(left, right)
        assert _field_change_detail(change, left, right) == (
            "type changed from 'value_object' to 'has_one'"
        )

    def test_an_unchanged_value_object_is_not_a_change(self):
        field = {"kind": "value_object", "target": "shop.Tier"}

        assert _field_change_kind(field, dict(field)) is None
