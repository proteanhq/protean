import json
from pathlib import Path

import pytest

from protean import Event
from protean.scaffold.model_parser import (
    _RESERVED_FIELD_NAMES,
    ModelEmitError,
    ModelParseError,
    _emit_field,
    emit_model,
    parse_model,
)
from tests.scaffold.authored_auto_field_domain import (
    build_ir as authored_auto_field_ir,
)
from tests.scaffold.choices_field_domain import build_ir as choices_field_ir
from tests.scaffold.order_slice_domain import build_ir as order_slice_ir
from tests.scaffold.raising_slice_domain import build_ir
from tests.scaffold.second_command_domain import build_ir as second_command_ir
from tests.scaffold.two_events_domain import build_ir as two_events_ir
from tests.scaffold.value_object_field_domain import build_ir as value_object_field_ir
from tests.scaffold.write_side_only_domain import build_ir as write_side_only_ir

# The Order slice text and its fragment. ADR-0041 gives them as its normative worked
# example. The projection key takes the ``string(key)`` form that replaces the
# ADR's ``identifier(key)``.
ORDER_MODEL = """aggregate Order:
    field name: string(max_length=100)

command CreateOrder:
    field name: string(max_length=100)

event OrderCreated:
    field order_id: string
    field name: string(max_length=100)

projection OrderSummary:
    field order_id: string(key)
    field name: string(max_length=100)

projector OrderProjector:
    for OrderSummary
    consumes OrderCreated
"""

ORDER_FRAGMENT = {
    "aggregate": {
        "name": "Order",
        "fields": {
            "name": {
                "kind": "standard",
                "type": "String",
                "max_length": 100,
                "required": True,
            }
        },
    },
    "command": {
        "name": "CreateOrder",
        "fields": {
            "name": {
                "kind": "standard",
                "type": "String",
                "max_length": 100,
                "required": True,
            }
        },
    },
    "event": {
        "name": "OrderCreated",
        "fields": {
            "order_id": {"kind": "standard", "type": "String", "required": True},
            "name": {
                "kind": "standard",
                "type": "String",
                "max_length": 100,
                "required": True,
            },
        },
    },
    "projection": {
        "name": "OrderSummary",
        "fields": {
            "order_id": {
                "kind": "standard",
                "type": "String",
                "identifier": True,
            },
            "name": {
                "kind": "standard",
                "type": "String",
                "max_length": 100,
                "required": True,
            },
        },
    },
    "projector": {
        "name": "OrderProjector",
        "for": "OrderSummary",
        "consumes": "OrderCreated",
    },
}


def _cluster_fqn(ir: dict) -> str:
    return next(iter(ir["clusters"]))


@pytest.mark.no_test_domain
class TestParseWorkedExample:
    def test_parses_to_the_adr_fragment(self):
        assert parse_model(ORDER_MODEL) == ORDER_FRAGMENT

    def test_write_side_only_has_no_read_side(self):
        # The event still carries the surfaced id: with no read side authored, the
        # generator derives the default projection from the event with that field as
        # its key (ADR-0041), so the model has to supply it either way.
        model = """aggregate Order:
    field name: string(max_length=100)

command CreateOrder:
    field name: string(max_length=100)

event OrderCreated:
    field order_id: string
    field name: string(max_length=100)
"""
        fragment = parse_model(model)
        assert "projection" not in fragment
        assert "projector" not in fragment
        assert set(fragment) == {"aggregate", "command", "event"}

    def test_blank_and_comment_lines_are_ignored(self):
        model = """# a leading comment
aggregate Order:

    # the aggregate's fields
    field name: string(max_length=100)

command CreateOrder:
    field name: string(max_length=100)

event OrderCreated:
    field order_id: string
    field name: string(max_length=100)
"""
        assert parse_model(model)["aggregate"]["name"] == "Order"

    def test_name_normalization_matches_protean_add(self):
        model = """aggregate order_item:
    field name: string(max_length=100)

command createOrderItem:
    field name: string(max_length=100)

event order_item_created:
    field order_item_id: string
    field name: string(max_length=100)
"""
        fragment = parse_model(model)
        assert fragment["aggregate"]["name"] == "OrderItem"
        assert fragment["command"]["name"] == "CreateOrderItem"
        assert fragment["event"]["name"] == "OrderItemCreated"

    def test_name_with_a_combining_mark_is_accepted(self):
        # A combining mark is a valid Python identifier character, so the name rule of
        # the grammar accepts it. ``\w`` does not match it. The name captures are
        # non-whitespace tokens rather than ``\w+`` so such a name reaches the
        # ``isidentifier`` check instead of being rejected as a malformed line first.
        # The letter "a" followed by a combining acute accent, which is not the U+00E1
        # glyph.
        field = "a\u0301"
        # A combining mark inside the word, which ``\w`` does not match.
        block = "Orde\u0301r"
        assert field.isidentifier() and block.isidentifier()
        model = (
            "aggregate Order:\n"
            f"    field {field}: string(max_length=5)\n"
            f"command {block}:\n"
            f"    field {field}: string(max_length=5)\n"
            "event OrderCreated:\n"
            "    field order_id: string\n"
            f"    field {field}: string(max_length=5)\n"
        )
        fragment = parse_model(model)
        assert field in fragment["aggregate"]["fields"]
        assert fragment["command"]["name"] == block


@pytest.mark.no_test_domain
class TestParseEveryPrimitive:
    def test_every_type_and_both_constraints(self):
        model = """aggregate Thing:
    field a: string
    field c: integer
    field d: float
    field e: boolean
    field f: date
    field g: datetime
    field i: string(max_length=50)

command CreateThing:
    field name: string

event ThingCreated:
    field thing_id: string
    field name: string
"""
        fields = parse_model(model)["aggregate"]["fields"]
        assert fields["a"] == {"kind": "standard", "type": "String", "required": True}
        assert fields["c"] == {"kind": "standard", "type": "Integer", "required": True}
        assert fields["d"] == {"kind": "standard", "type": "Float", "required": True}
        assert fields["e"] == {"kind": "standard", "type": "Boolean", "required": True}
        assert fields["f"] == {"kind": "standard", "type": "Date", "required": True}
        assert fields["g"] == {"kind": "standard", "type": "DateTime", "required": True}
        assert fields["i"] == {
            "kind": "standard",
            "type": "String",
            "max_length": 50,
            "required": True,
        }
        assert set(fields) == {"a", "c", "d", "e", "f", "g", "i"}

    def test_string_writes_a_required_standard_string(self):
        model = (
            "aggregate Order:\n    field note: string\n\n"
            "command CreateOrder:\n    field note: string\n\n"
            "event OrderCreated:\n    field order_id: string\n"
        )
        fields = parse_model(model)["aggregate"]["fields"]
        assert fields["note"] == {
            "kind": "standard",
            "type": "String",
            "required": True,
        }

    def test_unknown_type_lists_the_six_grammar_types(self):
        model = "aggregate Order:\n    field ref: uuid\n"
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        assert exc.value.line == 2
        assert str(exc.value).endswith(
            "expected one of string, integer, float, boolean, date, datetime"
        )


@pytest.mark.no_test_domain
class TestParseRemovedTypes:
    @pytest.mark.parametrize("token", ["text", "text(max_length=10)"])
    def test_text_names_its_replacement(self, token):
        model = f"aggregate Order:\n    field name: string\n    field note: {token}\n"
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        assert exc.value.line == 3
        message = str(exc.value)
        assert "'text'" in message
        assert "'string'" in message

    @pytest.mark.parametrize("token", ["identifier", "identifier(key)"])
    def test_identifier_names_string_and_key(self, token):
        head, tail = _KEYED_PROJECTION
        model = _write_side(head.format(key=token), tail)
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        # The projection's 'field order_id: ...' line is the 12th physical line.
        assert exc.value.line == 12
        message = str(exc.value)
        assert "'identifier'" in message
        assert "'string'" in message
        assert "'string(key)'" in message

    def test_identifier_on_the_event_raises(self):
        model = (
            "aggregate Order:\n    field name: string\n\n"
            "command CreateOrder:\n    field name: string\n\n"
            "event OrderCreated:\n    field order_id: identifier\n"
        )
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        assert exc.value.line == 8
        assert "'identifier' left the grammar" in str(exc.value)


def _inherited_public_members(cls: type) -> frozenset[str]:
    return frozenset(name for name in dir(cls) if not name.startswith("_"))


def _write_side(*extra_blocks: str) -> str:
    base = """aggregate Order:
    field name: string(max_length=100)

command CreateOrder:
    field name: string(max_length=100)

event OrderCreated:
    field order_id: string
    field name: string(max_length=100)
"""
    return base + "".join(extra_blocks)


_KEYED_PROJECTION = (
    (
        "\nprojection OrderSummary:\n    field order_id: {key}\n"
        "    field name: string(max_length=100)\n"
    ),
    "\nprojector OrderProjector:\n    for OrderSummary\n    consumes OrderCreated\n",
)


@pytest.mark.no_test_domain
class TestParseProjectionKey:
    def test_string_key_is_a_flagged_string_with_no_required(self):
        head, tail = _KEYED_PROJECTION
        fragment = parse_model(_write_side(head.format(key="string(key)"), tail))

        assert fragment["projection"]["fields"]["order_id"] == {
            "kind": "standard",
            "type": "String",
            "identifier": True,
        }

    @pytest.mark.parametrize(
        "key", ["string(key, max_length=36)", "string(max_length=36, key)"]
    )
    def test_key_combines_with_max_length_in_either_order(self, key):
        head, tail = _KEYED_PROJECTION
        fragment = parse_model(_write_side(head.format(key=key), tail))

        assert fragment["projection"]["fields"]["order_id"] == {
            "kind": "standard",
            "type": "String",
            "identifier": True,
            "max_length": 36,
        }

    @pytest.mark.parametrize(
        ("block", "line"),
        [
            ("aggregate Order:\n    field order_id: string(key)\n", 2),
            ("command CreateOrder:\n    field order_id: string(key)\n", 2),
            ("event OrderCreated:\n    field order_id: string(key)\n", 2),
        ],
        ids=["aggregate", "command", "event"],
    )
    def test_string_key_outside_a_projection_raises(self, block, line):
        with pytest.raises(ModelParseError) as exc:
            parse_model(block)

        assert exc.value.line == line
        assert "'key' is valid only on a string field of a projection" in str(exc.value)


@pytest.mark.no_test_domain
class TestParseRejections:
    # Each test asserts both the reported line and a rule-identifying substring of
    # the message, so a wrong branch that raises at the same physical line cannot
    # pass in place of the rule under test.

    def test_bad_keyword(self):
        with pytest.raises(ModelParseError) as exc:
            parse_model("widget Order:\n    field name: string\n")
        assert exc.value.line == 1
        assert "unknown block keyword" in str(exc.value)

    def test_non_identifier_name(self):
        with pytest.raises(ModelParseError) as exc:
            parse_model("aggregate 2Bad:\n    field name: string\n")
        assert exc.value.line == 1
        assert "is not a valid name" in str(exc.value)

    def test_python_keyword_name(self):
        with pytest.raises(ModelParseError) as exc:
            parse_model("aggregate class:\n    field name: string\n")
        assert exc.value.line == 1
        assert "is a Python keyword" in str(exc.value)

    def test_name_that_normalizes_to_an_invalid_class_name(self):
        # ``_2fa`` passes ``isidentifier()`` but normalizes to ``2fa``, which is
        # not a valid class name.
        with pytest.raises(ModelParseError) as exc:
            parse_model("aggregate _2fa:\n    field name: string\n")
        assert exc.value.line == 1
        assert "does not normalize to a valid class name" in str(exc.value)

    def test_aggregate_name_whose_slug_is_a_python_keyword(self):
        # ``class_`` normalizes to the valid class ``Class`` but to the slug
        # ``class``, a keyword. ``plan_add_slice`` rejects that pair too, and the
        # aggregate's slug is what the surfaced id is derived from.
        with pytest.raises(ModelParseError) as exc:
            parse_model("aggregate class_:\n    field name: string\n")
        assert exc.value.line == 1
        assert "module variable" in str(exc.value)

    def test_aggregate_name_whose_slug_disagrees_with_add(self):
        # ``add aB`` splits the authored name once and takes both names off it: the
        # class ``AB`` and the slug ``a_b``. The model carries the class name. ``AB`` is
        # one word, so the same slice would be written to ``ab/`` with an ``ab_id``.
        # The parser rejects the name, so ``add`` and the model text always write a
        # slice to the same directory.
        with pytest.raises(ModelParseError) as exc:
            parse_model("aggregate aB:\n    field name: string\n")
        assert exc.value.line == 1
        assert "'protean add aB'" in str(exc.value)
        assert "Name the aggregate 'AB'" in str(exc.value)

    def test_reserved_identity_field_name_on_the_aggregate(self):
        # The framework injects the aggregate's ``id`` and replaces an authored ``id``
        # with it, so the generator would drop the declaration here.
        model = "aggregate Order:\n    field id: string\n"
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        assert exc.value.line == 2
        assert "is reserved" in str(exc.value)

    def test_reserved_factory_field_name_on_the_aggregate(self):
        model = "aggregate Order:\n    field create: string\n"
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        assert exc.value.line == 2
        assert "is reserved" in str(exc.value)

    @pytest.mark.parametrize(
        ("block", "line"),
        [
            ("aggregate Order:\n    field Meta: string\n", 2),
            ("command CreateOrder:\n    field Meta: string\n", 2),
            ("event OrderCreated:\n    field Meta: string\n", 2),
            ("projection OrderSummary:\n    field Meta: string\n", 2),
        ],
        ids=["aggregate", "command", "event", "projection"],
    )
    def test_reserved_meta_field_name(self, block, line):
        # Protean refuses any class attribute named ``Meta`` as an inner options
        # class, so the grammar refuses a field of that name on every element.
        with pytest.raises(ModelParseError) as exc:
            parse_model(block)
        assert exc.value.line == line
        assert "'Meta' is reserved" in str(exc.value)

    def test_reserved_inherited_member_field_name(self):
        # ``raise_`` is a method every aggregate inherits, and the generated
        # ``create`` calls it to publish the event. A field of that name shadows it
        # on the instance, so ``self.raise_(event)`` would be a string.
        model = "aggregate Order:\n    field raise_: string\n"
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        assert exc.value.line == 2
        assert "is reserved" in str(exc.value)

    def test_reserved_names_are_read_off_the_base_classes(self):
        # The reservation is introspected, not listed by hand, so it covers the
        # inherited surface of each block and cannot fall behind it.
        assert "raise_" in _RESERVED_FIELD_NAMES["aggregate"]
        assert "to_dict" in _RESERVED_FIELD_NAMES["event"]
        assert _inherited_public_members(Event) <= _RESERVED_FIELD_NAMES["event"]
        # Nothing underscore-prefixed needs reserving: no field name may start with
        # one, so those are left out of the table.
        assert not any(n.startswith("_") for n in _RESERVED_FIELD_NAMES["aggregate"])

    def test_leading_underscore_field_name(self):
        # The namespace scan skips a leading underscore, so an authored ``_token``
        # never reaches the model: the field would vanish on promotion.
        model = "aggregate Order:\n    field _token: string\n"
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        assert exc.value.line == 2
        assert "may not start with an underscore" in str(exc.value)

    def test_reserved_name_is_allowed_where_it_is_not_declared(self):
        # ``create`` is reserved on the aggregate, not on the event: the reservation
        # is per block, so this parses.
        model = (
            "aggregate Order:\n    field name: string\n\n"
            "command CreateOrder:\n    field name: string\n\n"
            "event OrderCreated:\n    field order_id: string\n"
            "    field create: string\n"
        )
        assert "create" in parse_model(model)["event"]["fields"]

    def test_event_without_the_surfaced_id(self):
        # The read side keys on the surfaced id and has no other source for it
        # (ADR-0041), so an event that omits it is rejected on the event header.
        model = (
            "aggregate Order:\n    field name: string\n\n"
            "command CreateOrder:\n    field name: string\n\n"
            "event OrderCreated:\n    field name: string\n\n"
            "projection OrderSummary:\n    field order_id: string(key)\n"
            "    field name: string\n\n"
            "projector OrderProjector:\n    for OrderSummary\n"
            "    consumes OrderCreated\n"
        )
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        # The 'event OrderCreated:' header is the 7th physical line.
        assert exc.value.line == 7
        assert "must carry 'order_id'" in str(exc.value)

    def test_write_side_only_event_without_the_surfaced_id(self):
        # The rule does not depend on a read side being authored: the generator
        # derives the default projection from the event and keys it on this field.
        model = (
            "aggregate Order:\n    field name: string\n\n"
            "command CreateOrder:\n    field name: string\n\n"
            "event OrderCreated:\n    field name: string\n"
        )
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        assert exc.value.line == 7
        assert "must carry 'order_id'" in str(exc.value)

    def test_surfaced_id_of_the_wrong_type(self):
        # The grammar surfaces the reference as a string. An integer cannot hold
        # the aggregate's id.
        model = (
            "aggregate Order:\n    field name: string\n\n"
            "command CreateOrder:\n    field name: string\n\n"
            "event OrderCreated:\n    field order_id: integer\n"
        )
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        assert exc.value.line == 8
        assert str(exc.value).endswith(
            "the surfaced id 'order_id' must be a string, not integer"
        )

    def test_surfaced_id_may_be_a_string(self):
        model = (
            "aggregate Order:\n    field name: string\n\n"
            "command CreateOrder:\n    field name: string\n\n"
            "event OrderCreated:\n    field order_id: string\n"
        )
        assert parse_model(model)["event"]["fields"]["order_id"] == {
            "kind": "standard",
            "type": "String",
            "required": True,
        }

    def test_surfaced_id_may_carry_a_bound(self):
        # A bound on the surfaced id parses. Whether it is wide enough to hold an
        # id depends on the domain's ``identity_type`` and ``identity_strategy``,
        # which live in the composition root the model text does not carry, so
        # promotion owns that check (ADR-0041) and the parser does not guess.
        model = (
            "aggregate Order:\n    field name: string\n\n"
            "command CreateOrder:\n    field name: string\n\n"
            "event OrderCreated:\n    field order_id: string(max_length=5)\n"
        )
        assert parse_model(model)["event"]["fields"]["order_id"]["max_length"] == 5

    def test_max_length_too_long_to_read(self):
        # A decimal token past CPython's int-from-string digit limit still has to
        # report as a ModelParseError, not escape as a raw ValueError.
        model = f"aggregate Order:\n    field name: string(max_length={'9' * 5000})\n"
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        assert exc.value.line == 2
        assert "too long to read" in str(exc.value)

    def test_empty_constraint_list(self):
        model = "aggregate Order:\n    field name: string()\n"
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        assert exc.value.line == 2
        assert "empty constraint list" in str(exc.value)

    def test_max_length_with_a_unicode_numeric(self):
        # A superscript two satisfies ``isdigit`` but not ``int()``. Every violation
        # has to raise ModelParseError, and a raw ValueError must not escape.
        model = "aggregate Order:\n    field name: string(max_length=\u00b2)\n"
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        assert exc.value.line == 2
        assert "max_length must be a positive integer" in str(exc.value)

    def test_non_aggregate_name_with_a_keyword_slug_is_accepted(self):
        # Only the aggregate's slug is load-bearing (it derives the surfaced id).
        # ``command class_:`` gives the valid class ``Class``, and ADR-0041's grammar
        # admits any non-keyword identifier as a block name.
        model = (
            "aggregate Order:\n    field name: string\n\n"
            "command class_:\n    field name: string\n\n"
            "event OrderCreated:\n    field order_id: string\n"
        )
        assert parse_model(model)["command"]["name"] == "Class"

    def test_unknown_field_type(self):
        model = "aggregate Order:\n    field name: str\n"
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        assert exc.value.line == 2
        assert "unknown field type" in str(exc.value)

    def test_python_keyword_field_name(self):
        model = "aggregate Order:\n    field class: string\n"
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        assert exc.value.line == 2
        assert "is a Python keyword" in str(exc.value)

    def test_duplicate_field_name(self):
        model = "aggregate Order:\n    field name: string\n    field name: integer\n"
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        assert exc.value.line == 3
        assert "duplicate field" in str(exc.value)

    def test_max_length_on_non_string(self):
        model = "aggregate Order:\n    field count: integer(max_length=5)\n"
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        assert exc.value.line == 2
        assert "max_length is valid only on string fields" in str(exc.value)

    def test_non_positive_max_length(self):
        model = "aggregate Order:\n    field name: string(max_length=0)\n"
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        assert exc.value.line == 2
        assert "max_length must be a positive integer" in str(exc.value)

    def test_duplicate_max_length_constraint(self):
        model = "aggregate Order:\n    field name: string(max_length=5, max_length=6)\n"
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        assert exc.value.line == 2
        assert "duplicate 'max_length' constraint" in str(exc.value)

    def test_duplicate_key_constraint(self):
        model = _write_side(
            "\nprojection OrderSummary:\n    field order_id: string(key, key)\n"
        )
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        # The 'field order_id: string(key, key)' line is the 12th physical line.
        assert exc.value.line == 12
        assert "duplicate 'key' constraint" in str(exc.value)

    def test_key_on_an_integer_projection_field(self):
        model = _write_side(
            "\nprojection OrderSummary:\n    field order_id: string(key)\n"
            "    field count: integer(key)\n",
            "\nprojector OrderProjector:\n    for OrderSummary\n"
            "    consumes OrderCreated\n",
        )
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        # The offending 'field count: integer(key)' is the 13th physical line.
        assert exc.value.line == 13
        assert "'key' is valid only on a string field of a projection" in str(exc.value)

    def test_two_aggregates(self):
        model = _write_side("\naggregate Extra:\n    field name: string\n")
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        # The second aggregate header is the 11th physical line.
        assert exc.value.line == 11
        assert "more than one aggregate" in str(exc.value)

    def test_two_commands(self):
        model = _write_side("\ncommand Second:\n    field name: string\n")
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        # The second command header is the 11th physical line.
        assert exc.value.line == 11
        assert "more than one command" in str(exc.value)

    def test_two_events(self):
        model = _write_side("\nevent Second:\n    field name: string\n")
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        # The second event header is the 11th physical line.
        assert exc.value.line == 11
        assert "more than one event" in str(exc.value)

    def test_no_aggregate(self):
        model = """command CreateOrder:
    field name: string

event OrderCreated:
    field name: string
"""
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        assert exc.value.line == len(model.splitlines())
        assert "must define exactly one aggregate" in str(exc.value)

    def test_no_command(self):
        model = """aggregate Order:
    field name: string

event OrderCreated:
    field name: string
"""
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        # A missing block is reported at the end of the model.
        assert exc.value.line == len(model.splitlines())
        assert "must define exactly one command" in str(exc.value)

    def test_no_event(self):
        model = """aggregate Order:
    field name: string

command CreateOrder:
    field name: string
"""
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        assert exc.value.line == len(model.splitlines())
        assert "must define exactly one event" in str(exc.value)

    def test_empty_string(self):
        with pytest.raises(ModelParseError) as exc:
            parse_model("")
        assert exc.value.line == 1
        assert "must define exactly one aggregate" in str(exc.value)

    def test_whitespace_only(self):
        with pytest.raises(ModelParseError) as exc:
            parse_model("   \n  \n")
        assert exc.value.line == 2
        assert "must define exactly one aggregate" in str(exc.value)

    def test_non_string_input(self):
        with pytest.raises(ModelParseError) as exc:
            parse_model(None)  # type: ignore[arg-type]
        assert exc.value.line == 1
        assert "must be a string" in str(exc.value)

    def test_projector_without_projection(self):
        model = _write_side(
            "\nprojector OrderProjector:\n    for OrderSummary\n"
            "    consumes OrderCreated\n"
        )
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        # The projector header, with no projection before it, is the 11th physical
        # line.
        assert exc.value.line == 11
        assert "read side needs both a projection and a projector" in str(exc.value)

    def test_for_names_an_undefined_projection(self):
        model = _write_side(
            "\nprojection OrderSummary:\n    field order_id: string(key)\n",
            "\nprojector OrderProjector:\n    for WrongName\n"
            "    consumes OrderCreated\n",
        )
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        # The 'for WrongName' line is the 15th physical line.
        assert exc.value.line == 15
        assert "does not name the model's projection" in str(exc.value)

    def test_consumes_names_an_undefined_event(self):
        model = _write_side(
            "\nprojection OrderSummary:\n    field order_id: string(key)\n",
            "\nprojector OrderProjector:\n    for OrderSummary\n"
            "    consumes WrongEvent\n",
        )
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        # The 'consumes WrongEvent' line is the 16th physical line.
        assert exc.value.line == 16
        assert "does not name the model's" in str(exc.value)

    def test_projection_field_absent_from_event(self):
        model = _write_side(
            "\nprojection OrderSummary:\n    field order_id: string(key)\n"
            "    field missing: string\n",
            "\nprojector OrderProjector:\n    for OrderSummary\n"
            "    consumes OrderCreated\n",
        )
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        # The 'field missing: string' line is the 13th physical line.
        assert exc.value.line == 13
        assert "is not on the event" in str(exc.value)

    def test_projection_field_shape_mismatch(self):
        # The event declares ``name`` as ``string(max_length=100)``.
        model = _write_side(
            "\nprojection OrderSummary:\n    field order_id: string(key)\n"
            "    field name: string(max_length=50)\n",
            "\nprojector OrderProjector:\n    for OrderSummary\n"
            "    consumes OrderCreated\n",
        )
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        # The 'field name: string(max_length=50)' line is the 13th physical line.
        assert exc.value.line == 13
        assert "does not match the shape" in str(exc.value)

    def test_projection_with_no_key(self):
        model = _write_side(
            "\nprojection OrderSummary:\n    field name: string(max_length=100)\n",
            "\nprojector OrderProjector:\n    for OrderSummary\n"
            "    consumes OrderCreated\n",
        )
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        # The error points at the projection header, the 11th physical line.
        assert exc.value.line == 11
        assert "needs exactly one 'key' field" in str(exc.value)

    def test_projection_with_two_keys(self):
        model = _write_side(
            "\nprojection OrderSummary:\n    field order_id: string(key)\n"
            "    field alt_id: string(key)\n",
            "\nprojector OrderProjector:\n    for OrderSummary\n"
            "    consumes OrderCreated\n",
        )
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        # The second key field is the 13th physical line.
        assert exc.value.line == 13
        assert "more than one 'key' field" in str(exc.value)

    def test_projection_key_must_be_slug_id(self):
        # The aggregate surfaces ``order_id``, so ``wrong_id`` cannot be the key.
        model = _write_side(
            "\nprojection OrderSummary:\n    field wrong_id: string(key)\n",
            "\nprojector OrderProjector:\n    for OrderSummary\n"
            "    consumes OrderCreated\n",
        )
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        # The 'field wrong_id' key line is the 12th physical line.
        assert exc.value.line == 12
        assert "projection key must be" in str(exc.value)

    def test_indented_line_before_any_header(self):
        with pytest.raises(ModelParseError) as exc:
            parse_model("    field name: string\n")
        assert exc.value.line == 1
        assert "indented line appears before any block header" in str(exc.value)

    def test_malformed_header_without_colon(self):
        with pytest.raises(ModelParseError) as exc:
            parse_model("aggregate Order\n    field name: string\n")
        assert exc.value.line == 1
        assert "malformed block header" in str(exc.value)

    def test_non_identifier_field_name(self):
        with pytest.raises(ModelParseError) as exc:
            parse_model("aggregate Order:\n    field 2x: string\n")
        assert exc.value.line == 2
        assert "is not a valid name" in str(exc.value)

    def test_body_line_that_is_not_a_field(self):
        with pytest.raises(ModelParseError) as exc:
            parse_model("aggregate Order:\n    not a field line\n")
        assert exc.value.line == 2
        assert "expected a field line" in str(exc.value)

    def test_empty_max_length_constraint(self):
        with pytest.raises(ModelParseError) as exc:
            parse_model("aggregate Order:\n    field name: string(max_length=)\n")
        assert exc.value.line == 2
        assert "malformed constraint" in str(exc.value)

    def test_unknown_constraint(self):
        with pytest.raises(ModelParseError) as exc:
            parse_model("aggregate Order:\n    field name: string(weird)\n")
        assert exc.value.line == 2
        assert "unknown constraint" in str(exc.value)

    def test_duplicate_for_line(self):
        model = "projector P:\n    for A\n    for B\n"
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        assert exc.value.line == 3
        assert "duplicate 'for' line" in str(exc.value)

    def test_duplicate_consumes_line(self):
        model = "projector P:\n    consumes A\n    consumes B\n"
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        assert exc.value.line == 3
        assert "duplicate 'consumes' line" in str(exc.value)

    def test_projector_body_line_that_is_neither_for_nor_consumes(self):
        model = "projector P:\n    field x: string\n"
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        assert exc.value.line == 2
        assert "expected 'for <Projection>' or 'consumes <Event>'" in str(exc.value)

    def test_two_projections(self):
        model = _write_side(
            "\nprojection OrderSummary:\n    field order_id: string(key)\n",
            "\nprojection Other:\n    field order_id: string(key)\n",
            "\nprojector OrderProjector:\n    for OrderSummary\n"
            "    consumes OrderCreated\n",
        )
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        # The second projection header is the 14th physical line.
        assert exc.value.line == 14
        assert "more than one projection" in str(exc.value)

    def test_two_projectors(self):
        model = _write_side(
            "\nprojection OrderSummary:\n    field order_id: string(key)\n",
            "\nprojector OrderProjector:\n    for OrderSummary\n"
            "    consumes OrderCreated\n",
            "\nprojector Second:\n    for OrderSummary\n    consumes OrderCreated\n",
        )
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        # The second projector header is the 18th physical line.
        assert exc.value.line == 18
        assert "more than one projector" in str(exc.value)

    def test_projector_missing_for_line(self):
        model = _write_side(
            "\nprojection OrderSummary:\n    field order_id: string(key)\n",
            "\nprojector OrderProjector:\n    consumes OrderCreated\n",
        )
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        # The error points at the projector header, the 14th physical line.
        assert exc.value.line == 14
        assert "needs a 'for" in str(exc.value)

    def test_projector_missing_consumes_line(self):
        model = _write_side(
            "\nprojection OrderSummary:\n    field order_id: string(key)\n",
            "\nprojector OrderProjector:\n    for OrderSummary\n",
        )
        with pytest.raises(ModelParseError) as exc:
            parse_model(model)
        # The error points at the projector header, the 14th physical line.
        assert exc.value.line == 14
        assert "needs a 'consumes" in str(exc.value)


@pytest.mark.no_test_domain
class TestEmitter:
    def test_string_key_is_emitted_as_string_key(self):
        text = emit_model(_synthetic_ir(projections=_order_read_side()), "m.Order")

        assert "    field order_id: string(key)" in text.splitlines()

    def test_bounded_string_key_emits_max_length_then_key(self):
        read_side = _order_read_side(key_extra={"max_length": 40})
        text = emit_model(_synthetic_ir(projections=read_side), "m.Order")

        assert "    field order_id: string(max_length=40, key)" in text.splitlines()
        key = parse_model(text)["projection"]["fields"]["order_id"]
        assert key == {
            "kind": "standard",
            "type": "String",
            "identifier": True,
            "max_length": 40,
        }

    def test_the_implied_uuid_length_of_a_key_is_left_out(self):
        read_side = _order_read_side(key_extra={"max_length": 36})
        text = emit_model(_synthetic_ir(projections=read_side), "m.Order")

        assert "    field order_id: string(key)" in text.splitlines()

    @pytest.mark.parametrize(
        "entry",
        [
            {"kind": "text", "type": "Text", "required": True},
            {"kind": "identifier", "type": "Identifier", "required": True},
        ],
        ids=["text", "identifier"],
    )
    def test_a_removed_kind_raises_naming_the_field(self, entry):
        ir = _synthetic_ir(event_fields={"note": entry})
        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, "m.Order")
        assert "field 'note'" in str(exc.value)
        assert "which the grammar cannot express" in str(exc.value)

    @pytest.mark.parametrize(
        "entry",
        [
            {"kind": "standard", "required": True, "shared_type": "m.Email"},
            {
                "content_shared_type": "m.Email",
                "content_type": "String",
                "kind": "standard",
                "required": True,
                "type": "List",
            },
            {
                "content_shared_type": "m.Email",
                "kind": "standard",
                "required": True,
                "type": "String",
            },
        ],
        ids=["the field", "the items", "the items key alone"],
    )
    def test_a_shared_type_raises_naming_the_field(self, entry):
        ir = _synthetic_ir(event_fields={"contact": entry})
        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, "m.Order")
        assert "field 'contact'" in str(exc.value)

    def test_a_removed_kind_on_the_projection_key_raises(self):
        read_side = _order_read_side(
            key_extra={"kind": "identifier", "type": "Identifier"}
        )
        with pytest.raises(ModelEmitError) as exc:
            emit_model(_synthetic_ir(projections=read_side), "m.Order")
        assert "field 'order_id'" in str(exc.value)
        assert "which the grammar cannot express" in str(exc.value)

    def test_a_required_key_flag_on_the_aggregate_raises(self):
        entry = {
            "kind": "standard",
            "type": "String",
            "identifier": True,
            "required": True,
        }
        ir = _synthetic_ir(aggregate_fields={"ref": entry})
        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, "m.Order")
        assert "field 'ref' is flagged as a key outside a projection" in str(exc.value)

    def test_eligible_cluster_emits_parseable_text(self):
        ir = order_slice_ir()
        text = emit_model(ir, _cluster_fqn(ir))
        assert parse_model(text) == ORDER_FRAGMENT

    def test_fields_are_name_sorted(self):
        ir = order_slice_ir()
        text = emit_model(ir, _cluster_fqn(ir))
        event_body = text.split("event OrderCreated:\n", 1)[1]
        assert (
            event_body.splitlines()[0].strip() == "field name: string(max_length=100)"
        )
        assert event_body.splitlines()[1].strip() == "field order_id: string"

    def test_injected_identity_is_filtered(self):
        ir = order_slice_ir()
        text = emit_model(ir, _cluster_fqn(ir))
        assert "field id:" not in text

    def test_fact_event_is_not_emitted(self):
        # A fact event in the events map is not counted as a second authored event
        # and is not emitted. The aggregate's ``fact_events`` option is a separate
        # matter, checked in TestEmitterIneligibility: the grammar cannot carry it.
        ir = _synthetic_ir()
        ir["clusters"]["m.Order"]["events"]["m.OrderFact"] = {
            "name": "OrderFact",
            "__type__": "M.OrderFact.v1",
            "is_fact_event": True,
            "fields": {
                "name": {"kind": "standard", "type": "String", "required": True}
            },
        }
        text = emit_model(ir, "m.Order")
        assert "event OrderCreated:" in text
        assert "Fact" not in text

    def test_write_side_only_emits_three_blocks(self):
        ir = write_side_only_ir()
        text = emit_model(ir, _cluster_fqn(ir))
        assert "projection" not in text
        assert "projector" not in text
        fragment = parse_model(text)
        assert set(fragment) == {"aggregate", "command", "event"}

    def test_unknown_cluster_raises(self):
        ir = order_slice_ir()
        with pytest.raises(ModelEmitError):
            emit_model(ir, "nope.Missing")

    @pytest.mark.parametrize(
        ("entry", "in_projection"),
        [
            ({"kind": "standard", "type": "String", "identifier": True}, False),
            ({"kind": "standard", "type": "Integer", "identifier": True}, True),
        ],
        ids=["string-outside-projection", "integer-in-projection"],
    )
    def test_a_key_flag_outside_a_projection_string_raises(self, entry, in_projection):
        with pytest.raises(ModelEmitError) as exc:
            _emit_field("ref", entry, in_projection)
        assert "flagged as a key outside a projection string field" in str(exc.value)

    def test_a_key_flag_on_a_projection_string_emits_key(self):
        entry = {"kind": "standard", "type": "String", "identifier": True}
        assert _emit_field("ref", entry, True) == "    field ref: string(key)"

    def test_value_object_field_raises(self):
        ir = value_object_field_ir()
        with pytest.raises(ModelEmitError):
            emit_model(ir, _cluster_fqn(ir))

    def test_second_command_raises(self):
        ir = second_command_ir()
        with pytest.raises(ModelEmitError):
            emit_model(ir, _cluster_fqn(ir))

    def test_choices_field_raises(self):
        ir = choices_field_ir()
        with pytest.raises(ModelEmitError):
            emit_model(ir, _cluster_fqn(ir))

    def test_non_default_aggregate_option_raises(self):
        # ``fact_events`` changes what the slice publishes at runtime, and the
        # grammar has no option syntax, so emitting would drop it in silence.
        ir = _synthetic_ir()
        ir["clusters"]["m.Order"]["aggregate"]["options"] = {
            "auto_add_id_field": True,
            "fact_events": True,
            "is_event_sourced": False,
            "limit": 100,
            "provider": "default",
            "schema_name": "order",
        }
        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, "m.Order")
        assert "fact_events=True" in str(exc.value)

    def test_non_default_database_names_the_class_keyword(self):
        # The IR key is ``provider``, and the class keyword a user sets is
        # ``database``.
        ir = _synthetic_ir()
        ir["clusters"]["m.Order"]["aggregate"]["options"] = {"provider": "reporting"}
        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, "m.Order")
        assert (
            "aggregate class keyword database='reporting' rather than 'default'"
            in str(exc.value)
        )

    def test_event_sourced_aggregate_option_raises(self):
        ir = _synthetic_ir()
        ir["clusters"]["m.Order"]["aggregate"]["options"] = {"is_event_sourced": True}
        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, "m.Order")
        # The IR key is ``is_event_sourced``, and the class keyword is
        # ``event_sourced``.
        assert "class keyword event_sourced=True" in str(exc.value)

    def test_name_derived_options_at_their_defaults_emit(self):
        # ``schema_name`` and ``stream_category`` hold no authored choice when they
        # match what promotion derives: the underscored class name, prefixed with the
        # domain's normalized name for the stream category.
        ir = _synthetic_ir()
        ir["clusters"]["m.Order"]["aggregate"]["options"] = {
            "provider": "default",
            "schema_name": "order",
            "stream_category": "m::order",
        }
        assert "aggregate Order:" in emit_model(ir, "m.Order")

    def test_aggregate_with_a_raising_factory_still_emits(self):
        # The builder reads ``method_edges`` off the source of an aggregate method
        # that raises an event, which is exactly the ``create`` factory the generator
        # writes. It is derived and fails open, so it must not make a slice
        # ineligible. The slice lives in its own module because the derivation needs
        # module-level qualnames (see raising_slice_domain).
        ir = build_ir()
        fqn = _cluster_fqn(ir)
        # Guard the premise: without the derived key present this proves nothing.
        assert "method_edges" in ir["clusters"][fqn]["aggregate"]

        text = emit_model(ir, fqn)
        assert "aggregate Order:" in text
        assert parse_model(text)["aggregate"]["name"] == "Order"

    def test_non_default_identity_type_raises(self):
        # ADR-0041 v1 covers a UUID stored as a string, which is what makes the
        # surfaced id an unconstrained string. An integer identity is nowhere in the
        # text, so promotion would restore the default.
        ir = _synthetic_ir()
        ir["domain"]["identity_type"] = "integer"
        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, "m.Order")
        assert "identity_type='integer'" in str(exc.value)

    def test_non_default_identity_strategy_raises(self):
        ir = _synthetic_ir()
        ir["domain"]["identity_strategy"] = "function"
        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, "m.Order")
        assert "identity_strategy='function'" in str(exc.value)

    def test_default_identity_emits(self):
        ir = _synthetic_ir()
        ir["domain"]["identity_strategy"] = "uuid"
        ir["domain"]["identity_type"] = "string"
        assert "aggregate Order:" in emit_model(ir, "m.Order")

    def test_versioned_command_raises(self):
        # ADR-0041 v1 has no version syntax. A command at ``__version__ = 2`` emits
        # text that promotes back to v1, changing the command's identity, so the
        # emitter refuses it rather than drop the version in silence.
        ir = _synthetic_ir()
        ir["clusters"]["m.Order"]["commands"]["m.CreateOrder"]["__version__"] = 2
        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, "m.Order")
        assert "version 2" in str(exc.value)

    def test_versioned_event_type_raises(self):
        # The same for the event, keyed off the ``vN`` suffix of ``__type__``: a v2
        # type would promote back to v1, changing the event's routing and its
        # upcaster chain.
        ir = _synthetic_ir()
        ir["clusters"]["m.Order"]["events"]["m.OrderCreated"]["__type__"] = (
            "M.OrderCreated.v2"
        )
        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, "m.Order")
        assert "M.OrderCreated.v2" in str(exc.value)

    def test_custom_stream_category_raises(self):
        # An author can set ``stream_category`` by hand. An override changes where the
        # slice's events are written, so the emitter must not treat it as a derived
        # value.
        ir = _synthetic_ir()
        ir["clusters"]["m.Order"]["aggregate"]["options"] = {
            "stream_category": "legacy::orders"
        }
        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, "m.Order")
        assert "stream_category=" in str(exc.value)

    def test_custom_schema_name_raises(self):
        ir = _synthetic_ir()
        ir["clusters"]["m.Order"]["aggregate"]["options"] = {"schema_name": "orders_v2"}
        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, "m.Order")
        assert "schema_name=" in str(exc.value)

    def test_custom_projection_schema_name_raises(self):
        projections = {
            "m.Report": {
                "projection": {
                    "name": "OrderSummary",
                    "options": {"schema_name": "summaries"},
                    "fields": {
                        "order_id": {
                            "kind": "standard",
                            "type": "String",
                            "identifier": True,
                        }
                    },
                },
                "projectors": {
                    "m.OrderProjector": {
                        "name": "OrderProjector",
                        "aggregates": ["m.Order"],
                        "handlers": {"M.OrderCreated.v1": ["on_order_created"]},
                    }
                },
            }
        }
        with pytest.raises(ModelEmitError) as exc:
            emit_model(_synthetic_ir(projections=projections), "m.Order")
        assert "schema_name=" in str(exc.value)

    def test_aggregate_database_model_raises(self):
        # A custom table name or raw index lives on the database model, which the
        # grammar cannot carry, so promotion would restore the derived table.
        ir = _synthetic_ir()
        ir["clusters"]["m.Order"]["database_models"] = {
            "m.OrderModel": {"name": "OrderModel", "schema_name": "orders"}
        }
        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, "m.Order")
        assert "m.OrderModel" in str(exc.value)

    def test_projection_database_model_raises(self):
        projections = {
            "m.Report": {
                "projection": {
                    "name": "OrderSummary",
                    "fields": {
                        "order_id": {
                            "kind": "standard",
                            "type": "String",
                            "identifier": True,
                        }
                    },
                },
                "database_models": {
                    "m.SummaryModel": {
                        "name": "SummaryModel",
                        "schema_name": "summaries",
                    }
                },
                "projectors": {
                    "m.OrderProjector": {
                        "name": "OrderProjector",
                        "aggregates": ["m.Order"],
                        "handlers": {"M.OrderCreated.v1": ["on_order_created"]},
                    }
                },
            }
        }
        with pytest.raises(ModelEmitError) as exc:
            emit_model(_synthetic_ir(projections=projections), "m.Order")
        assert "m.SummaryModel" in str(exc.value)

    def test_published_event_raises(self):
        # ``published`` puts the event in the domain's published language. The
        # grammar cannot carry it, so emitting would quietly make it internal.
        ir = _synthetic_ir()
        ir["clusters"]["m.Order"]["events"]["m.OrderCreated"]["published"] = True
        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, "m.Order")
        assert "published" in str(exc.value)

    def test_aggregate_invariants_raise(self):
        ir = _synthetic_ir()
        ir["clusters"]["m.Order"]["aggregate"]["invariants"] = {
            "pre": [{"name": "stock_is_reserved", "hash": "sha256:" + "a" * 64}],
            "post": [{"name": "name_is_not_blank", "hash": "sha256:" + "b" * 64}],
        }
        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, "m.Order")
        assert "['name_is_not_blank', 'stock_is_reserved']" in str(exc.value)

    def test_aggregate_invariant_names_from_an_older_ir_raise(self):
        ir = _synthetic_ir()
        ir["clusters"]["m.Order"]["aggregate"]["invariants"] = {
            "pre": [],
            "post": ["name_is_not_blank"],
        }
        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, "m.Order")
        assert "['name_is_not_blank']" in str(exc.value)

    def test_empty_invariants_are_not_a_refusal(self):
        ir = _synthetic_ir()
        ir["clusters"]["m.Order"]["aggregate"]["invariants"] = {"pre": [], "post": []}
        assert "aggregate Order:" in emit_model(ir, "m.Order")

    def test_description_is_dropped_not_refused(self):
        # A docstring reaches the IR as ``description``. It is documentation, the
        # same reason the grammar drops a field's, so it does not block emission.
        ir = _synthetic_ir()
        ir["clusters"]["m.Order"]["aggregate"]["description"] = "An order."
        assert "An order." not in emit_model(ir, "m.Order")

    def test_custom_projector_stream_categories_raises(self):
        projections = {
            "m.Report": {
                "projection": {
                    "name": "OrderSummary",
                    "fields": {
                        "order_id": {
                            "kind": "standard",
                            "type": "String",
                            "identifier": True,
                        }
                    },
                },
                "projectors": {
                    "m.OrderProjector": {
                        "name": "OrderProjector",
                        "aggregates": ["m.Order"],
                        "handlers": {"M.OrderCreated.v1": ["on_order_created"]},
                        "stream_categories": ["legacy::orders"],
                    }
                },
            }
        }
        with pytest.raises(ModelEmitError) as exc:
            emit_model(_synthetic_ir(projections=projections), "m.Order")
        assert "subscribes to" in str(exc.value)

    def test_projector_binding_by_default_stream_category_emits(self):
        # A projector may bind to this aggregate's stream through an explicit
        # ``stream_categories`` value and an empty ``aggregates`` list. When that value
        # is the aggregate's default category (``m::order`` here), the slice reads the
        # same stream as one that names the aggregate, so the emitter emits it: an empty
        # ``aggregates`` list is not a wider slice.
        projections = {
            "m.Report": {
                "projection": {
                    "name": "OrderSummary",
                    "fields": {
                        "order_id": {
                            "kind": "standard",
                            "type": "String",
                            "identifier": True,
                        },
                        "name": {
                            "kind": "standard",
                            "type": "String",
                            "required": True,
                        },
                    },
                },
                "projectors": {
                    "m.OrderProjector": {
                        "name": "OrderProjector",
                        "aggregates": [],
                        "handlers": {"M.OrderCreated.v1": ["on_order_created"]},
                        "stream_categories": ["m::order"],
                    }
                },
            }
        }
        text = emit_model(_synthetic_ir(projections=projections), "m.Order")
        assert "projector OrderProjector:" in text
        assert "for OrderSummary" in text
        assert "consumes OrderCreated" in text

    def test_projector_binding_by_non_default_stream_category_raises(self):
        # The same empty-``aggregates`` binding is refused when the explicit category is
        # not this aggregate's default: it reads a different stream than promotion would
        # rebuild from the wiring.
        projections = {
            "m.Report": {
                "projection": {
                    "name": "OrderSummary",
                    "fields": {
                        "order_id": {
                            "kind": "standard",
                            "type": "String",
                            "identifier": True,
                        }
                    },
                },
                "projectors": {
                    "m.OrderProjector": {
                        "name": "OrderProjector",
                        "aggregates": [],
                        "handlers": {"M.OrderCreated.v1": ["on_order_created"]},
                        "stream_categories": ["legacy::orders"],
                    }
                },
            }
        }
        with pytest.raises(ModelEmitError) as exc:
            emit_model(_synthetic_ir(projections=projections), "m.Order")
        assert "subscribes to" in str(exc.value)

    def test_projector_without_aggregates_or_stream_categories_raises(self):
        # A projector binds to a stream through ``aggregates`` or ``stream_categories``.
        # An IR that carries neither names no stream for this slice, so the emitter
        # refuses it instead of emitting a projector with no binding.
        projections = {
            "m.Report": {
                "projection": {
                    "name": "OrderSummary",
                    "fields": {
                        "order_id": {
                            "kind": "standard",
                            "type": "String",
                            "identifier": True,
                        }
                    },
                },
                "projectors": {
                    "m.OrderProjector": {
                        "name": "OrderProjector",
                        "aggregates": [],
                        "handlers": {"M.OrderCreated.v1": ["on_order_created"]},
                    }
                },
            }
        }
        with pytest.raises(ModelEmitError) as exc:
            emit_model(_synthetic_ir(projections=projections), "m.Order")
        assert "subscribes to" in str(exc.value)

    def test_unknown_aggregate_option_raises(self):
        # An option the table does not know is refused rather than guessed at, so a
        # new framework option cannot start being dropped in silence.
        ir = _synthetic_ir()
        ir["clusters"]["m.Order"]["aggregate"]["options"] = {"future_knob": "on"}
        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, "m.Order")
        assert (
            "sets the aggregate class keyword 'future_knob', which the grammar "
            "does not carry"
        ) in str(exc.value)

    def test_non_default_projection_option_raises(self):
        projections = {
            "m.Report": {
                "projection": {
                    "name": "OrderSummary",
                    "options": {"cache": "redis", "provider": "default"},
                    "fields": {
                        "order_id": {
                            "kind": "standard",
                            "type": "String",
                            "identifier": True,
                        }
                    },
                },
                "projectors": {
                    "m.OrderProjector": {
                        "name": "OrderProjector",
                        "aggregates": ["m.Order"],
                        "handlers": {"M.OrderCreated.v1": ["on_order_created"]},
                    }
                },
            }
        }
        with pytest.raises(ModelEmitError) as exc:
            emit_model(_synthetic_ir(projections=projections), "m.Order")
        assert "cache=" in str(exc.value)

    def test_non_default_projector_subscription_raises(self):
        projections = {
            "m.Report": {
                "projection": {
                    "name": "OrderSummary",
                    "fields": {
                        "order_id": {
                            "kind": "standard",
                            "type": "String",
                            "identifier": True,
                        }
                    },
                },
                "projectors": {
                    "m.OrderProjector": {
                        "name": "OrderProjector",
                        "aggregates": ["m.Order"],
                        "handlers": {"M.OrderCreated.v1": ["on_order_created"]},
                        "subscription": {
                            "config": {},
                            "profile": "fast",
                            "type": None,
                        },
                    }
                },
            }
        }
        with pytest.raises(ModelEmitError) as exc:
            emit_model(_synthetic_ir(projections=projections), "m.Order")
        assert "subscription" in str(exc.value)

    def test_projector_on_this_aggregate_for_another_event_is_ignored(self):
        # The renderer attaches a projector to a slice through the event handler map,
        # so a projector that names this aggregate but consumes a different event is
        # not this slice's read side. The model comes out write-side-only.
        projections = {
            "m.Report": {
                "projection": {"name": "PaymentSummary", "fields": {}},
                "projectors": {
                    "m.PaymentProjector": {
                        "name": "PaymentProjector",
                        "aggregates": ["m.Order"],
                        "handlers": {"M.PaymentReceived.v1": ["on_payment_received"]},
                    }
                },
            }
        }
        text = emit_model(_synthetic_ir(projections=projections), "m.Order")
        assert "projection" not in text
        assert "projector" not in text

    def test_multi_aggregate_projector_raises(self):
        # The shipped ordering example has a projector that spans several aggregates.
        example = (
            Path(__file__).resolve().parents[2]
            / "src"
            / "protean"
            / "ir"
            / "examples"
            / "ordering-ir.json"
        )
        ir = json.loads(example.read_text(encoding="utf-8"))
        with pytest.raises(ModelEmitError):
            emit_model(ir, "ecommerce.ordering.Order")


def _synthetic_ir(
    *,
    event_fields: dict | None = None,
    aggregate_fields: dict | None = None,
    projections: dict | None = None,
) -> dict:
    """Build an IR with only the keys the emitter reads.

    A real ``to_ir()`` never produces some of the field shapes and read-side wiring
    that reach the emitter's ineligibility branches.
    """
    clean = {"name": {"kind": "standard", "type": "String", "required": True}}
    # Every eligible event carries the aggregate's surfaced id. It goes in first so
    # a test that passes its own ``order_id`` overrides it.
    surfaced = {"order_id": {"kind": "standard", "type": "String", "required": True}}
    return {
        "clusters": {
            "m.Order": {
                "aggregate": {
                    "name": "Order",
                    "fields": aggregate_fields
                    if aggregate_fields is not None
                    else clean,
                },
                "commands": {
                    "m.CreateOrder": {"name": "CreateOrder", "fields": dict(clean)}
                },
                "events": {
                    "m.OrderCreated": {
                        "name": "OrderCreated",
                        "__type__": "M.OrderCreated.v1",
                        "fields": {
                            **surfaced,
                            **(
                                event_fields
                                if event_fields is not None
                                else dict(clean)
                            ),
                        },
                    }
                },
            }
        },
        "projections": projections or {},
        # The emitter derives an aggregate's default stream category from this.
        "domain": {"normalized_name": "m"},
    }


def _order_read_side(*, key_extra: dict | None = None) -> dict:
    """Build a valid Order read side for the default synthetic IR, keyed on ``order_id``.

    Args:
        key_extra: Entries to merge into the identity key's IR entry, such as a bound.
    """
    key = {"kind": "standard", "type": "String", "identifier": True}
    key.update(key_extra or {})
    return {
        "m.Report": {
            "projection": {
                "name": "OrderSummary",
                "fields": {
                    "order_id": key,
                    "name": {"kind": "standard", "type": "String", "required": True},
                },
            },
            "projectors": {
                "m.OrderProjector": {
                    "name": "OrderProjector",
                    "aggregates": ["m.Order"],
                    "handlers": {"M.OrderCreated.v1": ["on_order_created"]},
                }
            },
        }
    }


@pytest.mark.no_test_domain
class TestEmitterIneligibility:
    def test_cluster_not_in_the_ir_raises(self):
        with pytest.raises(ModelEmitError, match="is not in the IR"):
            emit_model(_synthetic_ir(), "m.Missing")

    def test_two_authored_events_raises(self):
        ir = two_events_ir()
        with pytest.raises(ModelEmitError):
            emit_model(ir, _cluster_fqn(ir))

    def test_aggregate_with_only_the_injected_id_emits_a_headerless_block(self):
        ir = _synthetic_ir(
            aggregate_fields={
                "id": {"kind": "auto", "type": "Auto", "auto_generated": True}
            }
        )
        text = emit_model(ir, "m.Order")
        # The injected id was the aggregate's only field, so the block is just its
        # header.
        assert "aggregate Order:\n\n" in text or text.startswith("aggregate Order:\n")
        assert "field id" not in text

    def test_field_max_length_on_non_string_raises(self):
        ir = _synthetic_ir(
            event_fields={
                "count": {
                    "kind": "standard",
                    "type": "Integer",
                    "max_length": 5,
                    "required": True,
                }
            }
        )
        with pytest.raises(ModelEmitError):
            emit_model(ir, "m.Order")

    def test_identifier_flag_outside_a_projection_raises(self):
        ir = _synthetic_ir(
            event_fields={
                "ref": {
                    "kind": "standard",
                    "type": "String",
                    "identifier": True,
                    "required": True,
                }
            }
        )
        with pytest.raises(ModelEmitError):
            emit_model(ir, "m.Order")

    def test_unexpressible_field_key_raises(self):
        ir = _synthetic_ir(
            event_fields={
                "status": {
                    "kind": "standard",
                    "type": "String",
                    "choices": ["A", "B"],
                    "required": True,
                }
            }
        )
        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, "m.Order")
        assert "choices" in str(exc.value)

    def test_optional_field_raises(self):
        # No ``required`` flag: the grammar has no optional form, so the emitter
        # raises rather than emit the field as required and change its meaning.
        ir = _synthetic_ir(
            event_fields={"note": {"kind": "standard", "type": "String"}}
        )
        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, "m.Order")
        assert "optional" in str(exc.value)

    def test_hand_set_min_length_raises(self):
        # A bound other than the implicit 1 is an author constraint the grammar cannot
        # carry, so the emitter raises and does not drop it.
        ir = _synthetic_ir(
            event_fields={
                "code": {
                    "kind": "standard",
                    "type": "String",
                    "min_length": 3,
                    "required": True,
                }
            }
        )
        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, "m.Order")
        assert "min_length" in str(exc.value)

    def test_explicit_min_length_zero_raises(self):
        # ``min_length=0`` on a required field accepts the empty string. The grammar
        # re-derives the implicit bound of 1, so emitting it would silently forbid
        # what the author allowed.
        ir = _synthetic_ir(
            event_fields={
                "note": {
                    "kind": "standard",
                    "type": "String",
                    "min_length": 0,
                    "required": True,
                }
            }
        )
        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, "m.Order")
        assert "min_length" in str(exc.value)

    def test_identity_key_carrying_the_implicit_min_length_still_emits(self):
        # An identity key carries the implicit non-empty bound as ``min_length: 1``.
        # The framework records the identical entry whether the author wrote
        # ``Identifier(required=True)`` or ``Identifier(min_length=1)`` (an identifier
        # entry never keeps ``required``), and promotion re-derives the bound, so the
        # emitter drops it and the key emits as ``string(key)``.
        projections = _order_read_side(key_extra={"min_length": 1})
        text = emit_model(_synthetic_ir(projections=projections), "m.Order")
        assert "field order_id: string(key)" in text
        assert "min_length" not in text

    def test_identity_key_with_a_wider_min_length_raises(self):
        # A bound other than the implicit 1 is an authored constraint the grammar
        # cannot carry, so a key that sets one is refused rather than emitted without
        # it and silently weakened on the round trip.
        projections = _order_read_side(key_extra={"min_length": 5})
        with pytest.raises(ModelEmitError) as exc:
            emit_model(_synthetic_ir(projections=projections), "m.Order")
        assert "min_length=5" in str(exc.value)

    def test_authored_auto_field_raises_rather_than_being_dropped(self):
        # ``IRBuilder`` gives an authored ``Auto`` field IR kind ``auto`` with no
        # ``auto_generated`` marker, the same kind as the injected identity. Only
        # the marker means "derived", so this field has to reach the type check and
        # raise, not be filtered out of the model.
        ir = authored_auto_field_ir()
        fqn = _cluster_fqn(ir)
        # Guard the premise: the authored field is kind ``auto`` and unmarked.
        sequence = ir["clusters"][fqn]["aggregate"]["fields"]["sequence"]
        assert sequence["kind"] == "auto"
        assert "auto_generated" not in sequence

        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, fqn)
        assert "sequence" in str(exc.value)

    def test_projection_keyed_on_other_than_the_surfaced_id_raises(self):
        # A projection keyed ``id`` rather than ``order_id`` is emittable field by
        # field, but the text does not read back, so the emitter refuses it instead
        # of returning a model ``parse_model`` rejects.
        projections = {
            "m.Report": {
                "projection": {
                    "name": "OrderSummary",
                    "fields": {
                        "id": {
                            "kind": "standard",
                            "type": "String",
                            "identifier": True,
                        }
                    },
                },
                "projectors": {
                    "m.OrderProjector": {
                        "name": "OrderProjector",
                        "aggregates": ["m.Order"],
                        "handlers": {"M.OrderCreated.v1": ["on_order_created"]},
                    }
                },
            }
        }
        with pytest.raises(ModelEmitError) as exc:
            emit_model(_synthetic_ir(projections=projections), "m.Order")
        assert "cannot read back" in str(exc.value)

    def test_projected_field_absent_from_the_event_raises(self):
        # Same contract on the other read-side rule: a projected field the event
        # does not source makes the emitted text unparseable, so emit refuses.
        projections = {
            "m.Report": {
                "projection": {
                    "name": "OrderSummary",
                    "fields": {
                        "order_id": {
                            "kind": "standard",
                            "type": "String",
                            "identifier": True,
                        },
                        "absent": {
                            "kind": "standard",
                            "type": "String",
                            "required": True,
                        },
                    },
                },
                "projectors": {
                    "m.OrderProjector": {
                        "name": "OrderProjector",
                        "aggregates": ["m.Order"],
                        "handlers": {"M.OrderCreated.v1": ["on_order_created"]},
                    }
                },
            }
        }
        ir = _synthetic_ir(
            event_fields={
                "order_id": {"kind": "standard", "type": "String", "required": True},
                "name": {"kind": "standard", "type": "String", "required": True},
            },
            projections=projections,
        )
        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, "m.Order")
        assert "cannot read back" in str(exc.value)

    def test_non_canonical_participant_name_raises(self):
        # A domain class written ``order_item`` gives the IR that name verbatim, and
        # the parser normalizes a block name to PascalCase, so the emitted text would
        # read back as a differently named aggregate. Refuse instead of renaming.
        ir = _synthetic_ir(
            event_fields={
                "order_item_id": {
                    "kind": "standard",
                    "type": "String",
                    "required": True,
                },
                "name": {"kind": "standard", "type": "String", "required": True},
            }
        )
        ir["clusters"]["m.Order"]["aggregate"]["name"] = "order_item"
        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, "m.Order")
        assert "reads back as 'OrderItem'" in str(exc.value)

    def test_event_without_the_surfaced_id_raises(self):
        # The guard covers the parser's rules without a second copy of them: an
        # event missing the surfaced id emits text that does not read back.
        ir = _synthetic_ir()
        del ir["clusters"]["m.Order"]["events"]["m.OrderCreated"]["fields"]["order_id"]
        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, "m.Order")
        assert "cannot read back" in str(exc.value)
        assert "must carry 'order_id'" in str(exc.value)

    def test_multi_aggregate_projector_raises(self):
        projections = {
            "m.Report": {
                "projection": {
                    "name": "OrderSummary",
                    "fields": {
                        "order_id": {
                            "kind": "standard",
                            "type": "String",
                            "identifier": True,
                        }
                    },
                },
                "projectors": {
                    "m.OrderProjector": {
                        "name": "OrderProjector",
                        "aggregates": ["m.Order", "m.Other"],
                        "handlers": {"M.OrderCreated.v1": ["on_order_created"]},
                    }
                },
            }
        }
        with pytest.raises(ModelEmitError):
            emit_model(_synthetic_ir(projections=projections), "m.Order")

    def test_multi_handler_projector_raises(self):
        projections = {
            "m.Report": {
                "projection": {"name": "OrderSummary", "fields": {}},
                "projectors": {
                    "m.OrderProjector": {
                        "name": "OrderProjector",
                        "aggregates": ["m.Order"],
                        "handlers": {
                            "M.OrderCreated.v1": ["on_created"],
                            "M.OrderRenamed.v1": ["on_renamed"],
                        },
                    }
                },
            }
        }
        with pytest.raises(ModelEmitError):
            emit_model(_synthetic_ir(projections=projections), "m.Order")

    def test_single_event_multi_method_projector_raises(self):
        # The projector handles one event with two methods, and the grammar cannot
        # express a projector with more than one handler.
        projections = {
            "m.Report": {
                "projection": {"name": "OrderSummary", "fields": {}},
                "projectors": {
                    "m.OrderProjector": {
                        "name": "OrderProjector",
                        "aggregates": ["m.Order"],
                        "handlers": {"M.OrderCreated.v1": ["on_created", "on_again"]},
                    }
                },
            }
        }
        with pytest.raises(ModelEmitError):
            emit_model(_synthetic_ir(projections=projections), "m.Order")

    def test_auto_generated_event_is_filtered(self):
        # A cluster carrying an authored event and an auto-generated one emits the
        # authored event only; the auto-generated event is not counted as a second.
        ir = _synthetic_ir()
        ir["clusters"]["m.Order"]["events"]["m.OrderDefaulted"] = {
            "name": "OrderDefaulted",
            "__type__": "M.OrderDefaulted.v1",
            "auto_generated": True,
            "fields": {
                "name": {"kind": "standard", "type": "String", "required": True}
            },
        }
        text = emit_model(ir, "m.Order")
        assert "event OrderCreated:" in text
        assert "OrderDefaulted" not in text

    def test_two_projectors_for_one_cluster_raises(self):
        one = {
            "name": "OrderProjector",
            "aggregates": ["m.Order"],
            "handlers": {"M.OrderCreated.v1": ["on_created"]},
        }
        projections = {
            "m.ReportA": {
                "projection": {"name": "SummaryA", "fields": {}},
                "projectors": {"m.PA": dict(one, name="PA")},
            },
            "m.ReportB": {
                "projection": {"name": "SummaryB", "fields": {}},
                "projectors": {"m.PB": dict(one, name="PB")},
            },
        }
        with pytest.raises(ModelEmitError):
            emit_model(_synthetic_ir(projections=projections), "m.Order")

    def test_projection_for_a_different_cluster_is_ignored(self):
        # A projector that names neither this cluster nor its event leaves the
        # slice write-side-only rather than raising.
        projections = {
            "m.Report": {
                "projection": {"name": "OtherSummary", "fields": {}},
                "projectors": {
                    "m.OtherProjector": {
                        "name": "OtherProjector",
                        "aggregates": ["m.Elsewhere"],
                        "handlers": {"M.Elsewhere.v1": ["on_it"]},
                    }
                },
            }
        }
        text = emit_model(_synthetic_ir(projections=projections), "m.Order")
        assert "projection" not in text
        assert "projector" not in text


# Field-entry keys the grammar carries. The round trip is an inverse over these.
# The grammar in ADR-0041 carries no other key. It leaves out ``min_length``,
# ``description`` and the injected identity.
_GRAMMAR_KEYS = {"kind", "type", "max_length", "identifier", "required"}


def _grammar_visible(entry: dict) -> dict:
    """Reduce an IR field entry to the keys the grammar carries.

    The parser writes a projection key as ``identifier`` with no ``required`` and
    without the length a UUID text identifier implies.
    """
    visible = {k: v for k, v in entry.items() if k in _GRAMMAR_KEYS}
    if visible.get("identifier"):
        visible.pop("required", None)
        if visible.get("max_length") == 36:
            del visible["max_length"]
    return visible


def _grammar_fields(fields: dict) -> dict:
    """Return the grammar-visible fields of an IR participant, without the injected id."""
    return {
        name: _grammar_visible(entry)
        for name, entry in fields.items()
        if not (entry.get("auto_generated") or entry.get("kind") == "auto")
    }


@pytest.mark.no_test_domain
class TestConformance:
    def test_order_slice_round_trip(self):
        ir = order_slice_ir()
        text = emit_model(ir, _cluster_fqn(ir))
        assert parse_model(text) == ORDER_FRAGMENT

    def test_round_trip_matches_the_source_ir(self):
        # The test compares the parsed fragment with the source IR's own entries, so any
        # emitter loss (a dropped constraint, an optional field coerced to required)
        # fails it. It also checks names and the projector's wiring against the source,
        # besides the hand-written ``ORDER_FRAGMENT``. The test then fails when the
        # emitter emits the wrong aggregate, command or event. It also fails on a
        # projector bound to the wrong projection or event.
        ir = order_slice_ir()
        fqn = _cluster_fqn(ir)
        cluster = ir["clusters"][fqn]
        fragment = parse_model(emit_model(ir, fqn))

        command = next(iter(cluster["commands"].values()))
        event = next(iter(cluster["events"].values()))
        assert fragment["aggregate"]["name"] == cluster["aggregate"]["name"]
        assert fragment["command"]["name"] == command["name"]
        assert fragment["event"]["name"] == event["name"]
        assert fragment["aggregate"]["fields"] == _grammar_fields(
            cluster["aggregate"]["fields"]
        )
        assert fragment["command"]["fields"] == _grammar_fields(command["fields"])
        assert fragment["event"]["fields"] == _grammar_fields(event["fields"])

        group = next(iter(ir["projections"].values()))
        projection = group["projection"]
        source_projector = next(iter(group["projectors"].values()))
        assert fragment["projection"]["name"] == projection["name"]
        assert fragment["projection"]["fields"] == _grammar_fields(projection["fields"])
        assert fragment["projector"]["name"] == source_projector["name"]
        assert fragment["projector"]["for"] == projection["name"]
        assert fragment["projector"]["consumes"] == event["name"]

    def test_the_source_ir_records_the_length_the_key_text_leaves_out(self):
        ir = order_slice_ir()
        group = next(iter(ir["projections"].values()))

        assert group["projection"]["fields"]["order_id"]["max_length"] == 36
        text = emit_model(ir, _cluster_fqn(ir))
        assert "    field order_id: string(key)" in text.splitlines()

    def test_implicit_min_length_reaches_the_ir_and_is_dropped(self):
        # The implicit non-empty bound a required string field carries (ADR-0026)
        # is applied as pydantic ``MinLen(1)`` metadata, so ``IRBuilder`` reads it
        # back and the IR entry carries ``min_length: 1`` even though the fixture
        # never sets it. The emitter drops exactly that value: refusing it would
        # make every required string field ineligible, the ADR worked example
        # included. A value other than 1 still raises
        # (``test_hand_set_min_length_raises``).
        ir = order_slice_ir()
        fqn = _cluster_fqn(ir)
        authored = ir["clusters"][fqn]["aggregate"]["fields"]["name"]
        assert authored["min_length"] == 1

        fragment = parse_model(emit_model(ir, fqn))
        assert "min_length" not in fragment["aggregate"]["fields"]["name"]

    def test_write_side_only_round_trip(self):
        ir = write_side_only_ir()
        text = emit_model(ir, _cluster_fqn(ir))
        fragment = parse_model(text)
        assert set(fragment) == {"aggregate", "command", "event"}
        assert fragment["aggregate"] == {
            "name": "Order",
            "fields": {
                "name": {
                    "kind": "standard",
                    "type": "String",
                    "max_length": 100,
                    "required": True,
                }
            },
        }
        assert fragment["event"]["fields"]["order_id"] == {
            "kind": "standard",
            "type": "String",
            "required": True,
        }
