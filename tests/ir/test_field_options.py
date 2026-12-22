"""The field options, Enum types and invariant entries the IR records."""

import copy
import functools
import importlib.util
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from pathlib import Path

import jsonschema
import pytest

from protean import Aggregate, Entity, ValueObject
from protean.domain import Domain
from protean.exceptions import IncorrectUsageError
from protean.fields import (
    Auto,
    Date,
    DateTime,
    Reference,
    String,
    field,
    timestamp,
)
from protean.fields import ValueObject as ValueObjectField
from protean.fields.validators import (
    MinLengthValidator,
    MinValueValidator,
    RegexValidator,
)
from protean.ir import load_schema
from protean.ir.source_hash import source_hash
from protean.utils import fqn
from protean.utils.reflection import declared_fields
from tests.ir.support.source_hash import domain as hashed
from tests.ir.support.source_hash import edited, plain

SUPPORT = Path(plain.__file__).parent


class Size(Enum):
    S = "S"
    M = "M"
    L = "L"


class OrderStatus(Enum):
    PLACED = "PLACED"
    DRAFT = "DRAFT"


def check_items(value):
    return value


def check_address(value):
    return value


def check_sku(value):
    return value


def check_prefix(value):
    return value


def check_range(value, low):
    return value >= low


class CallOnly:
    def __call__(self, value):
        return value


class Address(ValueObject):
    city: str


class OrderItem(Entity):
    sku: str


class Order(Aggregate):
    ref: str = field(init=False, default="R")
    locked: str = field(frozen=True)
    created_at: datetime = timestamp(on="create")
    updated_at: datetime = timestamp(on="save")
    items: list[OrderItem] = field(
        default_factory=list,
        min_length=1,
        max_length=5,
        frozen=True,
        validators=[check_items],
        description="Line items",
    )
    address: Address = field(validators=[check_address])
    name: str = field(max_length=20, error_messages={"max_length": "Too long"})
    placed_at = DateTime(auto_now_add=True)
    touched_at = DateTime(auto_now=True)
    placed_on = Date(auto_now_add=True)
    maybe_strs: list[str | None]
    strs: list[str]
    sizes: list[Size]
    maybe_sizes: set[Size | None]
    size_map: dict[str, Size]
    maybe_ints: dict[str, int | None]
    status: OrderStatus
    draft_status: OrderStatus = field(choices=[OrderStatus.DRAFT])
    old_status = String(choices=OrderStatus)
    listed = String(choices=["b", "a"])
    sku: str = field(validators=[check_sku, check_prefix])
    pattern_sku: str = field(pattern=r"[A-Z]{3}")
    min_three: str = field(validators=[MinLengthValidator(3)])
    letters: str = field(validators=[RegexValidator(r"[A-Z]{3}")])
    ranged: int = field(validators=[functools.partial(check_range, low=1)])
    price: Decimal = field(validators=[MinValueValidator(Decimal("0.01"))])
    born: date = field(validators=[MinValueValidator(date(1999, 12, 31))])
    measured: int = field(validators=[len])
    called: str = field(validators=[CallOnly()])
    checked_old = String(validators=[check_sku])
    plain_field: str
    billing = ValueObjectField(Address, description="Billing address")
    shipping = ValueObjectField(Address, error_messages={"required": "Need one"})


class Part(Entity):
    sku: str


class Shelf(Aggregate):
    part: Part | None = field(
        init=False,
        frozen=True,
        error_messages={"frozen": "Fixed"},
        validators=[check_items],
    )
    addrs: list[Address] = field(
        default_factory=list,
        init=False,
        frozen=True,
        error_messages={"frozen": "Fixed"},
        validators=[check_items],
    )
    addr_set: set[Address] = field(
        default_factory=set,
        init=False,
        frozen=True,
        error_messages={"frozen": "Fixed"},
        validators=[check_items],
    )
    addr_map: dict[str, Address] = field(
        default_factory=dict,
        init=False,
        frozen=True,
        error_messages={"frozen": "Fixed"},
        validators=[check_items],
    )


class Slot(Entity):
    sku: str


class Tray(Entity):
    sku: str


class Rack(Aggregate):
    zero_floor: list[Slot] = field(min_length=0)
    defaulted: list[Tray] = field(default_factory=list)


def _build(*aggregates, entities=()):
    domain = Domain(name="Field Options")
    try:
        domain.register(Address)
        for cls in aggregates:
            domain.register(cls)
        for cls, owner in entities:
            domain.register(cls, part_of=owner)
        domain.init(traverse=False)
        return domain.to_ir()
    finally:
        domain.close()


@pytest.fixture(scope="module")
def ir():
    return _build(Order, entities=[(OrderItem, Order)])


@pytest.fixture(scope="module")
def fields(ir):
    return ir["clusters"][fqn(Order)]["aggregate"]["fields"]


def _aggregate(ir, cls):
    return ir["clusters"][fqn(cls)]["aggregate"]


@pytest.mark.no_test_domain
class TestOptionKeys:
    def test_init_false_is_recorded(self, fields):
        assert fields["ref"]["init"] is False
        assert "init" not in fields["plain_field"]

    def test_frozen_is_recorded(self, fields):
        assert fields["locked"]["frozen"] is True
        assert "frozen" not in fields["plain_field"]

    @pytest.mark.parametrize(
        "name, role", [("created_at", "create"), ("updated_at", "save")]
    )
    def test_timestamp_records_its_role(self, fields, name, role):
        assert fields[name]["timestamp"] == role
        assert "auto_now" not in fields[name]
        assert "auto_now_add" not in fields[name]

    @pytest.mark.parametrize(
        "name, flag",
        [
            ("placed_at", "auto_now_add"),
            ("touched_at", "auto_now"),
            ("placed_on", "auto_now_add"),
        ],
    )
    def test_old_form_auto_now_keeps_its_flag(self, fields, name, flag):
        assert fields[name][flag] is True
        assert "timestamp" not in fields[name]

    def test_child_list_records_its_options(self, fields):
        items = fields["items"]
        assert items["min_length"] == 1
        assert items["max_length"] == 5
        assert items["frozen"] is True
        assert items["description"] == "Line items"
        assert items["validators"] == [
            {
                "name": f"{__name__}.check_items",
                "hash": source_hash(check_items),
            }
        ]

    def test_a_child_list_records_a_declared_min_length_of_zero(self):
        ir = _build(Rack, entities=[(Slot, Rack), (Tray, Rack)])
        rack_fields = _aggregate(ir, Rack)["fields"]
        assert rack_fields["zero_floor"]["min_length"] == 0
        assert "min_length" not in rack_fields["defaulted"]

    def test_value_object_field_records_its_validators(self, fields):
        assert fields["address"]["validators"] == [
            {
                "name": f"{__name__}.check_address",
                "hash": source_hash(check_address),
            }
        ]

    def test_value_object_descriptor_records_its_description(self, fields):
        assert fields["billing"]["description"] == "Billing address"

    def test_error_messages_are_recorded(self, fields):
        assert fields["name"]["error_messages"] == {"max_length": "Too long"}
        assert "error_messages" not in fields["plain_field"]

    def test_value_object_descriptor_records_only_its_own_error_messages(self, fields):
        assert fields["shipping"]["error_messages"] == {"required": "Need one"}
        assert "error_messages" not in fields["billing"]

    @pytest.mark.parametrize("name", ["part", "addrs", "addr_set", "addr_map"])
    def test_each_child_and_value_object_kind_records_its_options(self, name):
        ir = _build(Shelf, entities=[(Part, Shelf)])
        entry = _aggregate(ir, Shelf)["fields"][name]
        assert entry["init"] is False
        assert entry["frozen"] is True
        assert entry["error_messages"] == {"frozen": "Fixed"}
        assert entry["validators"] == [
            {"name": f"{__name__}.check_items", "hash": source_hash(check_items)}
        ]

    def test_an_old_form_descriptor_records_its_validators(self, fields):
        assert fields["checked_old"]["validators"] == [
            {"name": f"{__name__}.check_sku", "hash": source_hash(check_sku)}
        ]

    def test_a_descriptor_given_an_iterator_records_and_keeps_its_validators(self):
        class Parcel(Aggregate):
            sender = ValueObjectField(
                Address, validators=(check for check in [check_address])
            )

        ir = _build(Parcel)
        assert _aggregate(ir, Parcel)["fields"]["sender"]["validators"] == [
            {"name": f"{__name__}.check_address", "hash": source_hash(check_address)}
        ]
        assert declared_fields(Parcel)["sender"].validators == [check_address]

    @pytest.mark.parametrize("name", ["placed_at", "old_status", "billing"])
    def test_an_old_form_descriptor_has_no_init_key(self, fields, name):
        assert "init" not in fields[name]

    def test_a_plain_field_has_no_new_key(self, fields):
        new_keys = {
            "init",
            "frozen",
            "timestamp",
            "error_messages",
            "validators",
            "enum_type",
            "content_nullable",
            "content_choices",
            "content_enum_type",
        }
        assert set(fields["plain_field"]) & new_keys == set()


@pytest.mark.no_test_domain
class TestCollectionContent:
    def test_optional_items_are_nullable(self, fields):
        assert fields["maybe_strs"]["content_type"] == "String"
        assert fields["maybe_strs"]["content_nullable"] is True

    def test_plain_items_have_no_content_keys(self, fields):
        assert fields["strs"]["content_type"] == "String"
        content_keys = {"content_nullable", "content_choices", "content_enum_type"}
        assert set(fields["strs"]) & content_keys == set()

    @pytest.mark.parametrize("name", ["sizes", "maybe_sizes", "size_map"])
    def test_enum_items_record_their_choices_and_type(self, fields, name):
        entry = fields[name]
        assert entry["content_type"] == "String"
        assert entry["content_choices"] == ["L", "M", "S"]
        assert entry["content_enum_type"] == fqn(Size)

    def test_an_optional_enum_set_is_nullable(self, fields):
        assert fields["maybe_sizes"]["content_nullable"] is True
        assert "content_nullable" not in fields["sizes"]

    def test_optional_dict_values_are_nullable(self, fields):
        assert fields["maybe_ints"]["content_type"] == "Integer"
        assert fields["maybe_ints"]["content_nullable"] is True


@pytest.mark.no_test_domain
class TestEnumType:
    @pytest.mark.parametrize("name", ["status", "old_status"])
    def test_an_enum_field_records_its_type_and_sorted_values(self, fields, name):
        assert fields[name]["enum_type"] == fqn(OrderStatus)
        assert fields[name]["choices"] == ["DRAFT", "PLACED"]

    def test_an_enum_field_with_a_choices_list_keeps_its_type(self, fields):
        assert fields["draft_status"]["enum_type"] == fqn(OrderStatus)
        assert fields["draft_status"]["choices"] == ["DRAFT"]

    def test_a_choices_list_has_no_enum_type(self, fields):
        assert fields["listed"]["choices"] == ["a", "b"]
        assert "enum_type" not in fields["listed"]


@pytest.mark.no_test_domain
class TestValidatorEntries:
    def test_validators_keep_their_declared_order(self, fields):
        assert fields["sku"]["validators"] == [
            {"name": f"{__name__}.check_sku", "hash": source_hash(check_sku)},
            {"name": f"{__name__}.check_prefix", "hash": source_hash(check_prefix)},
        ]

    def test_a_pattern_option_writes_no_validators(self, fields):
        assert fields["pattern_sku"]["pattern"] == "[A-Z]{3}"
        assert "validators" not in fields["pattern_sku"]

    def test_a_validator_object_records_its_class_and_args(self, fields):
        (entry,) = fields["min_three"]["validators"]
        assert entry["name"] == "protean.fields.validators.MinLengthValidator"
        assert entry["args"] == {"min_length": 3}

    def test_a_regex_validator_records_its_pattern(self, fields):
        (entry,) = fields["letters"]["validators"]
        assert entry["args"]["regex"] == "[A-Z]{3}"

    def test_a_partial_records_its_bound_args(self, fields):
        (entry,) = fields["ranged"]["validators"]
        assert entry["name"] == f"functools.partial({__name__}.check_range)"
        assert entry["args"] == {"low": 1}

    @pytest.mark.parametrize("name, value", [("price", "0.01"), ("born", "1999-12-31")])
    def test_args_take_their_json_form(self, fields, name, value):
        (entry,) = fields[name]["validators"]
        assert entry["args"] == {"min_value": value}

    def test_a_builtin_validator_records_no_hash(self, fields):
        assert fields["measured"]["validators"] == [{"name": "builtins.len"}]

    def test_a_call_only_object_records_no_args(self, fields):
        (entry,) = fields["called"]["validators"]
        assert entry == {
            "name": f"{__name__}.CallOnly",
            "hash": source_hash(CallOnly),
        }

    def test_two_lambdas_on_one_line_hash_apart(self):
        ir = _build(hashed.PairedChecks)
        first, second = _aggregate(ir, hashed.PairedChecks)["fields"]["code"][
            "validators"
        ]
        assert first["hash"] != second["hash"]
        assert first["hash"] == source_hash(
            hashed.PairedChecks.__container_fields__["code"]._validators[0]
        )

    def test_another_field_argument_on_the_lambda_line_keeps_the_hash(self):
        ir = _build(hashed.ShortCode, hashed.LongCode)
        short = _aggregate(ir, hashed.ShortCode)["fields"]["code"]
        long = _aggregate(ir, hashed.LongCode)["fields"]["code"]
        assert short["max_length"] != long["max_length"]
        assert short["validators"][0]["hash"] == long["validators"][0]["hash"]

    def test_a_two_line_lambda_body_edit_changes_the_hash(self):
        assert source_hash(plain.TWO_LINES[0]) != source_hash(edited.TWO_LINES[0])

    def test_a_partial_hash_follows_the_body_and_args_follow_the_value(self):
        assert source_hash(functools.partial(edited.is_short, limit=5)) != (
            source_hash(plain.SHORT)
        )
        assert source_hash(functools.partial(plain.is_short, limit=6)) == (
            source_hash(plain.SHORT)
        )

    def test_a_nested_lambda_hashes_apart_from_its_inner_lambda(self):
        outer = plain.NESTED[0]
        assert source_hash(outer) != source_hash(outer(1))


@pytest.mark.no_test_domain
class TestValidatorErrors:
    def test_an_argument_kept_under_another_name_raises(self):
        class Limited:
            def __init__(self, limit):
                self.max_length = limit

            def __call__(self, value):
                return value

        class Bad(Aggregate):
            code: str = field(validators=[Limited(3)])

        with pytest.raises(IncorrectUsageError) as exc:
            _build(Bad)
        assert "Limited" in str(exc.value)
        assert "`limit`" in str(exc.value)

    def test_an_argument_holding_a_callable_raises(self):
        class Wrapping:
            def __init__(self, check):
                self.check = check

            def __call__(self, value):
                return self.check(value)

        class Bad(Aggregate):
            code: str = field(validators=[Wrapping(check_sku)])

        with pytest.raises(IncorrectUsageError) as exc:
            _build(Bad)
        assert "Wrapping" in str(exc.value)
        assert "`check`" in str(exc.value)

    @pytest.mark.parametrize("value", [Decimal("0.01"), date(1999, 12, 31)])
    def test_an_enum_argument_whose_values_are_not_str_or_int_raises(self, value):
        Floor = Enum("Floor", {"LOW": value})

        class Bad(Aggregate):
            code: str = field(
                validators=[functools.partial(check_range, low=Floor.LOW)]
            )

        with pytest.raises(IncorrectUsageError) as exc:
            _build(Bad)
        assert "`low`" in str(exc.value)


@pytest.mark.no_test_domain
class TestInvariantEntries:
    def test_invariants_are_entries_sorted_by_name(self):
        invariants = _aggregate(_build(hashed.Basket), hashed.Basket)["invariants"]
        assert [e["name"] for e in invariants["pre"]] == ["basket_is_open"]
        assert [e["name"] for e in invariants["post"]] == [
            "lines_are_few",
            "total_is_positive",
        ]
        for entry in invariants["pre"] + invariants["post"]:
            assert entry["hash"].startswith("sha256:")

    def test_two_invariants_with_different_bodies_hash_apart(self):
        post = _aggregate(_build(hashed.Basket), hashed.Basket)["invariants"]["post"]
        assert post[0]["hash"] != post[1]["hash"]

    def _post_hash(self, cls):
        (entry,) = _aggregate(_build(cls), cls)["invariants"]["post"]
        return entry["hash"]

    def test_formatting_comments_and_docstrings_keep_the_hash(self):
        assert self._post_hash(hashed.Reformatted) == self._post_hash(hashed.Plain)

    def test_one_changed_comparison_changes_the_hash(self):
        assert self._post_hash(hashed.Edited) != self._post_hash(hashed.Plain)

    def test_a_changed_decorator_code_changes_the_hash(self):
        assert self._post_hash(hashed.Coded) != self._post_hash(hashed.Plain)

    def test_an_inherited_invariant_records_the_base_method_hash(self):
        assert self._post_hash(hashed.Derived) == self._post_hash(hashed.Plain)

    def test_the_checksum_follows_the_body_and_ignores_formatting(self):
        plain_sum = _tally_checksum("tally_plain.py")
        assert plain_sum == _tally_checksum("tally_reformatted.py")
        assert plain_sum != _tally_checksum("tally_edited.py")


def _tally_checksum(file_name):
    # Each variant loads under one module name, so the three IRs differ only
    # in the invariant entries.
    spec = importlib.util.spec_from_file_location(
        "tests.ir.support.source_hash.tally", SUPPORT / file_name
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return _build(module.Tally)["checksum"]


@pytest.mark.no_test_domain
class TestSchema:
    def test_an_ir_that_sets_every_option_validates(self, ir):
        jsonschema.validate(ir, load_schema())

    def test_an_auto_field_declares_its_option_keys(self):
        class Ticket(Aggregate):
            ref = Auto(
                identifier=True,
                init=False,
                frozen=True,
                description="Ticket number",
                validators=[check_sku],
                error_messages={"unique": "Taken"},
            )

        entry = _aggregate(_build(Ticket), Ticket)["fields"]["ref"]
        assert entry["kind"] == "auto"
        assert entry["init"] is False
        assert entry["frozen"] is True
        assert entry["description"] == "Ticket number"
        assert entry["error_messages"] == {"unique": "Taken"}
        self._validate_declared_keys(entry)

    def test_a_reference_declares_its_option_keys(self):
        class Ticket(Aggregate):
            title: str

        class Comment(Aggregate):
            ticket = Reference(
                Ticket,
                validators=[check_sku],
                error_messages={"required": "Pick a ticket"},
            )

        entry = _aggregate(_build(Ticket, Comment), Comment)["fields"]["ticket"]
        assert entry["kind"] == "reference"
        assert entry["error_messages"] == {"required": "Pick a ticket"}
        assert len(entry["validators"]) == 1
        self._validate_declared_keys(entry)

    @staticmethod
    def _validate_declared_keys(entry):
        # The published schema accepts undeclared keys, so close the entry's
        # definition to find one.
        defs = copy.deepcopy(load_schema()["$defs"])
        name = f"field_{entry['kind']}"
        defs[name]["additionalProperties"] = False
        jsonschema.validate(entry, {"$defs": defs, "$ref": f"#/$defs/{name}"})

    def test_an_ir_with_invariant_entries_validates(self):
        jsonschema.validate(_build(hashed.Basket), load_schema())

    def test_the_pattern_description_says_whole_value(self, fields):
        schema = load_schema()
        pattern = schema["$defs"]["field_standard"]["properties"]["pattern"]
        assert "whole value" in pattern["description"]
        assert fields["pattern_sku"]["pattern"] == "[A-Z]{3}"
