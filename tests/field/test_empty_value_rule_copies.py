"""Framework-built copies, the IR emitter and the outbox under the empty-value rule."""

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from protean import Aggregate, Command, Entity, Event
from protean.core.value_object import _value_object_from_entity
from protean.domain import Domain
from protean.exceptions import ValidationError
from protean.fields import FieldSpec, field
from protean.fields.association import _HasMany
from protean.scaffold.model_parser import ModelEmitError, emit_model, parse_model
from protean.utils.reflection import fields
from tests.field.empty_value_future_note import (
    FutureClassVarOrder,
    FutureLine,
    FutureMaybeOrder,
    FutureMixedGroups,
    FutureMixedOrder,
    FutureNestedMaybeOrder,
    FutureNestedOrder,
    FutureNote,
    FutureOrder,
    FutureQuotedBasket,
    FutureQuotedItem,
    FutureQuotedItemOrder,
    FutureQuotedLiftedOrder,
    FutureQuotedMaybeOrder,
    FutureQuotedMixedOrder,
    FutureQuotedOrder,
    FutureTypingBasket,
    FutureTypingDictOrder,
    FutureTypingItem,
    FutureTypingMaybeOrder,
    FutureTypingOrder,
    FutureTypingSetOrder,
)
from tests.field.empty_value_quoted_note import (
    QuotedLine,
    QuotedMaybeNote,
    QuotedNote,
)
from tests.support.empty_value_texts import ITEM_FIX, VALUE_FIX


class TestFactEventCopies:
    def test_fact_event_holds_the_empty_values_its_source_accepts(self, test_domain):
        class Photo(Aggregate, fact_events=True):
            caption: str = field(min_length=0)
            nick: str = field(default="", min_length=0)
            slots: list[str] = field(min_length=0)
            title: str = field(min_length=0, default="")

        test_domain.register(Photo)
        test_domain.init(traverse=False)
        photo = Photo(caption="", slots=[])
        test_domain.repository_for(Photo).add(photo)

        [message] = test_domain.event_store.read(
            f"{Photo.meta_.stream_category}-fact-{photo.id}"
        )
        fact = message.to_domain_object()

        assert (fact.caption, fact.nick, fact.slots, fact.title) == ("", "", [], "")

    def test_fact_event_of_a_required_list_field_spec_holds_an_empty_item(
        self, test_domain
    ):
        class Calendar(Aggregate, fact_events=True):
            slots = FieldSpec(list[str], required=True)

        test_domain.register(Calendar)
        test_domain.init(traverse=False)
        calendar = Calendar(slots=["a", ""])
        test_domain.repository_for(Calendar).add(calendar)

        [message] = test_domain.event_store.read(
            f"{Calendar.meta_.stream_category}-fact-{calendar.id}"
        )

        assert message.to_domain_object().slots == ["a", ""]

    def test_slots_and_its_fact_event_copy_carry_content_type_string(self, test_domain):
        class Calendar(Aggregate, fact_events=True):
            slots: list[str]

        test_domain.register(Calendar)
        test_domain.init(traverse=False)

        cluster = next(iter(test_domain.to_ir()["clusters"].values()))
        fact = next(e for e in cluster["events"].values() if e.get("is_fact_event"))

        assert cluster["aggregate"]["fields"]["slots"]["content_type"] == "String"
        assert fact["fields"]["slots"]["content_type"] == "String"


class TestACopyKeepsTheSourceFloor:
    @pytest.fixture
    def note_cls(self, test_domain):
        class Note(Aggregate, fact_events=True):
            body: str
            code: str = field(min_length=3)
            slots: list[str]
            meta: dict[str, Any]

        test_domain.register(Note)
        test_domain.init(traverse=False)
        return Note

    _VALID = {"body": "b", "code": "abc", "slots": ["a"], "meta": {"a": 1}}
    _EMPTY = [
        ({"body": ""}, f"String should have at least 1 character{VALUE_FIX}"),
        ({"code": "x"}, "String should have at least 3 characters"),
        (
            {"slots": []},
            f"List should have at least 1 item after validation, not 0{VALUE_FIX}",
        ),
        (
            {"meta": {}},
            f"Dictionary should have at least 1 item after validation, not 0{VALUE_FIX}",
        ),
    ]

    @pytest.mark.parametrize("change, message", _EMPTY)
    def test_the_fact_event_refuses_what_the_source_refuses(
        self, note_cls, change, message
    ):
        fact_cls = note_cls._fact_event_cls

        with pytest.raises(ValidationError) as exc:
            fact_cls(**{**self._VALID, **change})

        [name] = change
        assert exc.value.messages == {name: [message]}

    @pytest.mark.parametrize("change, message", _EMPTY)
    def test_the_value_object_refuses_what_the_source_refuses(
        self, note_cls, change, message
    ):
        NoteValue = _value_object_from_entity(note_cls)

        with pytest.raises(ValidationError) as exc:
            NoteValue(**{**self._VALID, **change})

        [name] = change
        assert exc.value.messages == {name: [message]}

    def test_the_fact_event_ir_carries_the_source_min_length(self, test_domain):
        class Note(Aggregate, fact_events=True):
            body: str
            code: str = field(min_length=3)
            caption: str = field(min_length=0)

        test_domain.register(Note)
        test_domain.init(traverse=False)

        cluster = next(iter(test_domain.to_ir()["clusters"].values()))
        fact = next(e for e in cluster["events"].values() if e.get("is_fact_event"))

        assert fact["fields"]["body"]["min_length"] == 1
        assert fact["fields"]["code"]["min_length"] == 3
        assert fact["fields"]["caption"]["min_length"] == 0


class TestACopyKeepsTheFloorOfAMixinField:
    @pytest.fixture
    def note_cls(self, test_domain):
        class NoteMixin:
            body: str
            slots: list[str]
            meta: dict[str, int]
            tags: list[str] | None = None

        class Note(NoteMixin, Aggregate, fact_events=True):
            pass

        test_domain.register(Note)
        test_domain.init(traverse=False)
        return Note

    @pytest.fixture(params=["fact_event", "value_object"])
    def copy_cls(self, request, note_cls):
        if request.param == "fact_event":
            return note_cls._fact_event_cls
        return _value_object_from_entity(note_cls)

    _VALID = {"body": "b", "slots": ["a"], "meta": {"a": 1}}

    @pytest.mark.parametrize(
        "change, message",
        [
            ({"body": ""}, f"String should have at least 1 character{VALUE_FIX}"),
            (
                {"slots": []},
                f"List should have at least 1 item after validation, not 0{VALUE_FIX}",
            ),
            (
                {"slots": [""]},
                f"item 0: String should have at least 1 character{ITEM_FIX}",
            ),
            (
                {"tags": [""]},
                f"item 0: String should have at least 1 character{ITEM_FIX}",
            ),
            (
                {"meta": {}},
                f"Dictionary should have at least 1 item after validation, not 0{VALUE_FIX}",
            ),
        ],
        ids=["body", "slots", "slot-item", "tag-item", "meta"],
    )
    def test_the_copy_refuses_what_the_source_refuses(self, copy_cls, change, message):
        with pytest.raises(ValidationError) as exc:
            copy_cls(**{**self._VALID, **change})

        [name] = change
        assert exc.value.messages == {name: [message]}

    def test_the_copy_holds_what_the_source_accepts(self, copy_cls):
        copy = copy_cls(**self._VALID, tags=None)

        assert (copy.body, copy.slots, copy.meta, copy.tags) == (
            "b",
            ["a"],
            {"a": 1},
            None,
        )


class TestEntityProjection:
    def test_the_value_object_accepts_the_empty_values_its_entity_accepts(
        self, test_domain
    ):
        class Album(Aggregate):
            name: str

        class Track(Entity, part_of=Album):
            caption: str = field(min_length=0)
            nick: str = field(default="", min_length=0)
            slots: list[str] = field(min_length=0)
            title: str = field(min_length=0, default="")
            labels = FieldSpec(list[str], required=True)

        test_domain.register(Album)
        test_domain.register(Track)
        test_domain.init(traverse=False)
        TrackValue = _value_object_from_entity(Track)

        value = TrackValue(caption="", nick="", slots=[], title="", labels=["a", ""])

        assert (value.caption, value.nick, value.slots, value.title) == (
            "",
            "",
            [],
            "",
        )
        assert value.labels == ["a", ""]


def _note_domain(allow_empty: bool) -> Domain:
    domain = Domain(name="Ordering", root_path=".")

    class Order(Aggregate):
        name: str = field(max_length=100)

    class CreateOrder(Command, part_of=Order):
        name: str = field(max_length=100)

    if allow_empty:

        class OrderNoted(Event, part_of=Order):
            order_id: str = field(max_length=None)
            note: str = field(min_length=0)

    else:

        class OrderNoted(Event, part_of=Order):
            order_id: str = field(max_length=None)
            note: str

    for cls in (Order, CreateOrder, OrderNoted):
        domain.register(cls)
    domain.init(traverse=False)
    return domain


def _cluster_fqn(ir: dict) -> str:
    return next(iter(ir["clusters"]))


@pytest.mark.no_test_domain
class TestTheEventModelEmitter:
    def test_note_with_min_length_zero_raises_naming_min_length_zero(self):
        ir = _note_domain(allow_empty=True).to_ir()

        with pytest.raises(ModelEmitError) as exc:
            emit_model(ir, _cluster_fqn(ir))

        assert "min_length=0" in str(exc.value)

    def test_note_round_trips_as_required_with_no_min_length(self):
        ir = _note_domain(allow_empty=False).to_ir()
        fqn = _cluster_fqn(ir)
        event = next(iter(ir["clusters"][fqn]["events"].values()))

        parsed = parse_model(emit_model(ir, fqn))["event"]["fields"]["note"]

        assert event["fields"]["note"]["min_length"] == 1
        assert parsed["required"] is True
        assert "min_length" not in parsed


@pytest.mark.no_test_domain
class TestTheOutbox:
    def test_an_event_with_no_fields_writes_an_empty_data_dict(self):
        domain = Domain(name="Test")
        domain.config["outbox"]["enabled"] = True
        domain.config["server"]["default_subscription_type"] = "stream"

        class Door(Aggregate):
            name: str

            def ring(self) -> None:
                self.raise_(DoorRang())

        class DoorRang(Event, part_of=Door):
            pass

        domain.register(Door)
        domain.register(DoorRang)
        domain.init(traverse=False)

        with domain.domain_context():
            door = Door(name="front")
            door.ring()
            domain.repository_for(Door).add(door)

            records = domain._get_outbox_repo("default").find_unprocessed()

            assert [r.type for r in records] == [DoorRang.__type__]
            assert records[0].data == {}
        domain.close()


class TestPostponedAnnotations:
    NONE_VALUES = {"lines": None, "picks": None, "kept": None, "first": None}

    @pytest.fixture
    def note_cls(self, test_domain):
        test_domain.register(FutureNote)
        test_domain.init(traverse=False)
        return FutureNote

    @pytest.mark.parametrize(
        "values, name",
        [({"body": "", "slots": ["a"]}, "body"), ({"body": "b", "slots": []}, "slots")],
    )
    def test_an_empty_body_or_slots_raises(self, note_cls, values, name):
        with pytest.raises(ValidationError) as exc:
            note_cls(**values)

        assert list(exc.value.messages) == [name]

    def test_a_list_of_a_class_declared_later_refuses_the_empty_list(self, test_domain):
        test_domain.register(FutureOrder)
        test_domain.register(FutureLine)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            FutureOrder(lines=[])

        assert list(exc.value.messages) == ["lines"]
        assert FutureOrder(lines=[FutureLine(sku="a")]).lines == [FutureLine(sku="a")]

    @pytest.mark.parametrize("name", ["lines", "picks", "kept"])
    def test_an_optional_list_of_a_class_declared_later_refuses_the_empty_list(
        self, test_domain, name
    ):
        test_domain.register(FutureMaybeOrder)
        test_domain.register(FutureLine)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            FutureMaybeOrder(**{**self.NONE_VALUES, name: []})

        assert exc.value.messages == {
            name: [
                f"List should have at least 1 item after validation, not 0{VALUE_FIX}"
            ]
        }

    def test_an_optional_list_or_item_of_a_class_declared_later_holds_none(
        self, test_domain
    ):
        test_domain.register(FutureMaybeOrder)
        test_domain.register(FutureLine)
        test_domain.init(traverse=False)

        order = FutureMaybeOrder(**self.NONE_VALUES)

        assert [order.lines, order.picks, order.kept, order.first] == [None] * 4

    @pytest.mark.parametrize(
        "order_cls, name, empty, one_item",
        [
            (FutureQuotedOrder, "lines", [], [FutureLine(sku="a")]),
            (FutureNestedOrder, "quoted_twice", [], [FutureLine(sku="a")]),
            (FutureTypingOrder, "lines", [], [FutureLine(sku="a")]),
            (FutureTypingSetOrder, "tags", set(), {FutureLine(sku="a")}),
            (FutureTypingDictOrder, "meta", {}, {"a": FutureLine(sku="a")}),
            (FutureTypingMaybeOrder, "lines", [], [FutureLine(sku="a")]),
        ],
    )
    def test_a_quoted_or_typing_alias_collection_refuses_only_the_empty_value(
        self, test_domain, order_cls, name, empty, one_item
    ):
        test_domain.register(order_cls)
        test_domain.register(FutureLine)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            order_cls(**{name: empty})

        assert list(exc.value.messages) == [name]
        assert getattr(order_cls(**{name: one_item}), name) == one_item

    def test_an_optional_typing_alias_list_holds_none(self, test_domain):
        test_domain.register(FutureTypingMaybeOrder)
        test_domain.register(FutureLine)
        test_domain.init(traverse=False)

        assert FutureTypingMaybeOrder(lines=None).lines is None

    @pytest.mark.parametrize("name", ["lines", "picks", "kept"])
    def test_a_quoted_optional_list_refuses_the_empty_list_and_holds_none(
        self, test_domain, name
    ):
        test_domain.register(FutureQuotedMaybeOrder)
        test_domain.register(FutureLine)
        test_domain.init(traverse=False)
        nones = {"lines": None, "picks": None, "kept": None}
        one_item = [FutureLine(sku="a")]

        with pytest.raises(ValidationError) as exc:
            FutureQuotedMaybeOrder(**{**nones, name: []})

        assert list(exc.value.messages) == [name]
        assert getattr(FutureQuotedMaybeOrder(**nones), name) is None
        order = FutureQuotedMaybeOrder(**{**nones, name: one_item})
        assert getattr(order, name) == one_item

    @pytest.mark.parametrize(
        "name", ["quoted", "alias", "optional", "union", "type_call", "none_type"]
    )
    def test_a_list_nested_in_optionals_refuses_the_empty_list_and_holds_none(
        self, test_domain, name
    ):
        test_domain.register(FutureNestedMaybeOrder)
        test_domain.register(FutureLine)
        test_domain.init(traverse=False)
        nones = {
            "quoted": None,
            "alias": None,
            "optional": None,
            "union": None,
            "type_call": None,
            "none_type": None,
        }
        one_item = [FutureLine(sku="a")]

        with pytest.raises(ValidationError) as exc:
            FutureNestedMaybeOrder(**{**nones, name: []})

        assert list(exc.value.messages) == [name]
        assert getattr(FutureNestedMaybeOrder(**nones), name) is None
        order = FutureNestedMaybeOrder(**{**nones, name: one_item})
        assert getattr(order, name) == one_item

    def test_a_postponed_class_variable_gets_no_floor(self, test_domain):
        test_domain.register(FutureClassVarOrder)
        test_domain.register(FutureLine)
        test_domain.init(traverse=False)

        assert "seen" not in fields(FutureClassVarOrder)
        assert FutureClassVarOrder(name="a").name == "a"

    @pytest.mark.parametrize("note_cls", [QuotedNote, QuotedMaybeNote])
    def test_a_quoted_alias_without_the_future_import_refuses_the_empty_list(
        self, test_domain, note_cls
    ):
        test_domain.register(note_cls)
        test_domain.register(QuotedLine)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            note_cls(lines=[])

        assert list(exc.value.messages) == ["lines"]
        assert note_cls(lines=[QuotedLine(sku="a")]).lines == [QuotedLine(sku="a")]

    def test_a_quoted_list_with_a_default_or_min_length_zero_accepts_the_empty_list(
        self, test_domain
    ):
        test_domain.register(FutureQuotedLiftedOrder)
        test_domain.register(FutureLine)
        test_domain.init(traverse=False)

        order = FutureQuotedLiftedOrder(lines=[], picks=[], kept=[])
        defaulted = FutureQuotedLiftedOrder(picks=[])

        assert (order.lines, order.picks, order.kept) == ([], [], [])
        assert (defaulted.lines, defaulted.kept) == ([], None)

    def test_a_quoted_optional_value_object_gets_no_floor(self, test_domain):
        test_domain.register(FutureQuotedItemOrder)
        test_domain.register(FutureLine)
        test_domain.init(traverse=False)
        line = FutureLine(sku="a")

        empty = FutureQuotedItemOrder(first=None, last=None)
        full = FutureQuotedItemOrder(first=line, last=line)

        assert (empty.first, empty.last) == (None, None)
        assert (full.first, full.last) == (line, line)

    @pytest.mark.parametrize(
        "basket_cls, item_cls",
        [
            (FutureQuotedBasket, FutureQuotedItem),
            (FutureTypingBasket, FutureTypingItem),
        ],
    )
    def test_a_quoted_or_typing_alias_list_of_a_child_entity_becomes_has_many(
        self, test_domain, basket_cls, item_cls
    ):
        test_domain.register(basket_cls)
        test_domain.register(item_cls)
        test_domain.init(traverse=False)

        basket = basket_cls(items=[item_cls(sku="a")])

        assert isinstance(fields(basket_cls)["items"], _HasMany)
        assert [item.sku for item in basket.items] == ["a"]

    @pytest.fixture
    def mixed_order_cls(self, test_domain):
        test_domain.register(FutureMixedOrder)
        test_domain.register(FutureLine)
        test_domain.init(traverse=False)
        return FutureMixedOrder

    @pytest.mark.parametrize("name", ["lines", "picks"])
    def test_a_mixin_list_of_a_class_declared_later_refuses_the_empty_list(
        self, mixed_order_cls, name
    ):
        valid = {"lines": [FutureLine(sku="a")], "picks": None, "first": None}

        with pytest.raises(ValidationError) as exc:
            mixed_order_cls(**{**valid, name: []})

        assert exc.value.messages == {
            name: [
                f"List should have at least 1 item after validation, not 0{VALUE_FIX}"
            ]
        }

    def test_a_mixin_list_of_a_class_declared_later_holds_accepted_values(
        self, mixed_order_cls
    ):
        line = FutureLine(sku="a")

        order = mixed_order_cls(lines=[line], picks=None, spare=[], first=None)

        assert (order.lines, order.picks, order.spare, order.first) == (
            [line],
            None,
            [],
            None,
        )

    @pytest.mark.parametrize("name", ["quoted", "alias", "inside"])
    def test_a_quoted_or_typing_alias_mixin_list_refuses_only_the_empty_list(
        self, test_domain, name
    ):
        test_domain.register(FutureQuotedMixedOrder)
        test_domain.register(FutureLine)
        test_domain.init(traverse=False)
        line = FutureLine(sku="a")
        valid = {"quoted": [line], "alias": [line], "inside": None}

        with pytest.raises(ValidationError) as exc:
            FutureQuotedMixedOrder(**{**valid, name: []})

        assert list(exc.value.messages) == [name]
        order = FutureQuotedMixedOrder(**{**valid, name: [line]})
        assert getattr(order, name) == [line]
        assert FutureQuotedMixedOrder(**valid).inside is None

    @pytest.mark.parametrize(
        "name, empty, kind",
        [
            ("rows", [], "List"),
            ("by_sku", {}, "Dictionary"),
            ("unique", set(), "Set"),
        ],
    )
    def test_a_mixin_collection_of_a_class_declared_later_floors_the_base_field(
        self, test_domain, name, empty, kind
    ):
        test_domain.register(FutureMixedGroups)
        test_domain.init(traverse=False)
        valid = {"rows": ["a"], "by_sku": {"a": "b"}, "unique": {"a"}}

        with pytest.raises(ValidationError) as exc:
            FutureMixedGroups(**{**valid, name: empty})

        assert exc.value.messages == {
            name: [
                f"{kind} should have at least 1 item after validation, not 0{VALUE_FIX}"
            ]
        }
        assert FutureMixedGroups(**valid).unique == {"a"}


@pytest.mark.no_test_domain
@pytest.mark.parametrize("seed", ["0", "1", "42"])
def test_a_set_item_error_names_the_item_by_value_under_any_hash_seed(seed):
    result = subprocess.run(
        [sys.executable, str(Path(__file__).with_name("empty_value_set_item_seed.py"))],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONHASHSEED": seed},
        check=True,
    )

    assert result.stdout.strip() == (
        f"item '': String should have at least 1 character{ITEM_FIX}"
    )
