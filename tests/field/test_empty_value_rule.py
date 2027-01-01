"""A required ``str`` or collection refuses an empty value (ADR-0050, decision 2)."""

import warnings
from typing import Annotated, Any, ClassVar

import pytest
from pydantic import field_validator
from pydantic_core import PydanticCustomError

from protean import (
    Aggregate,
    Command,
    Entity,
    Event,
    ProcessManager,
    Projection,
    Query,
    ValueObject,
)
from protean._deprecation import RemovedInProtean021Warning
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import FieldSpec, auto, field
from protean.ir.builder import IRBuilder
from protean.utils.mixins import handle
from tests.support.empty_value_texts import ITEM_FIX, VALUE_FIX

type Slot = Annotated[str, field(min_length=1)]


def _messages(cls, **values) -> dict:
    with pytest.raises(ValidationError) as exc:
        cls(**values)
    return exc.value.messages


class TestAStrWithNoNoneRefusesTheEmptyString:
    def test_body_str_built_with_empty_body_raises_naming_body(self, test_domain):
        class Note(Aggregate):
            body: str

        test_domain.register(Note)
        test_domain.init(traverse=False)

        assert _messages(Note, body="") == {
            "body": [f"String should have at least 1 character{VALUE_FIX}"]
        }

    def test_nickname_with_a_default_built_with_empty_nickname_raises(
        self, test_domain
    ):
        class Member(Aggregate):
            nickname: str = "anon"

        test_domain.register(Member)
        test_domain.init(traverse=False)

        assert Member().nickname == "anon"
        assert _messages(Member, nickname="") == {
            "nickname": [f"String should have at least 1 character{VALUE_FIX}"]
        }

    def test_nickname_that_sanitizes_to_empty_raises(self, test_domain):
        class Member(Aggregate):
            nickname: str = field(default="anon", sanitize=True)

        test_domain.register(Member)
        test_domain.init(traverse=False)

        # A comment-only input sanitizes to the empty string. bleach keeps
        # ``<b></b>`` as an allowed tag, so that input is not empty after sanitizing.
        assert _messages(Member, nickname="<!--nothing-->") == {
            "nickname": [
                f"String has 0 characters after sanitization, below min_length of 1{VALUE_FIX}"
            ]
        }
        assert Member(nickname="<!--x-->Ann").nickname == "Ann"

    def test_a_declared_min_length_and_an_identifier_name_no_way_to_be_empty(
        self, test_domain
    ):
        class Book(Aggregate):
            isbn: str = field(identifier=True, max_length=13)
            title: str = field(min_length=1)

        test_domain.register(Book)
        test_domain.init(traverse=False)

        assert _messages(Book, isbn="", title="") == {
            "isbn": ["String should have at least 1 character"],
            "title": ["String should have at least 1 character"],
        }

    def test_a_custom_text_and_choices_replace_the_message_that_names_the_fix(
        self, test_domain
    ):
        class Shirt(Aggregate):
            label: str = field(error_messages={"required": "Give a label"})
            size: str = field(choices=["S", "M"])
            tags: list[str] = field(error_messages={"required": "Give a tag"})

        test_domain.register(Shirt)
        test_domain.init(traverse=False)

        assert _messages(Shirt, label="", size="", tags=[""]) == {
            "label": ["Give a label"],
            "size": ["Input should be 'S' or 'M'"],
            "tags": ["item 0: Give a tag"],
        }

    def test_caption_with_min_length_zero_holds_the_empty_string(self, test_domain):
        class Photo(Aggregate):
            caption: str = field(min_length=0)

        test_domain.register(Photo)
        test_domain.init(traverse=False)

        assert Photo(caption="").caption == ""

    def test_name_with_min_length_three_names_a_minimum_of_three(self, test_domain):
        class Member(Aggregate):
            name: str = field(min_length=3)

        test_domain.register(Member)
        test_domain.init(traverse=False)

        assert _messages(Member, name="ab")["name"] == [
            "String should have at least 3 characters"
        ]

    def test_remark_str_or_none_with_a_none_default_holds_the_empty_string(
        self, test_domain
    ):
        class Ticket(Aggregate):
            remark: str | None = None

        test_domain.register(Ticket)
        test_domain.init(traverse=False)

        assert Ticket(remark="").remark == ""

    def test_notes_str_or_none_with_no_default_holds_the_empty_string(
        self, test_domain
    ):
        class Ticket(Aggregate):
            notes: str | None

        test_domain.register(Ticket)
        test_domain.init(traverse=False)

        assert Ticket(notes="").notes == ""

    def test_assigning_the_empty_string_after_construction_raises(self, test_domain):
        class Note(Aggregate):
            body: str

        test_domain.register(Note)
        test_domain.init(traverse=False)
        note = Note(body="text")

        with pytest.raises(ValidationError) as exc:
            note.body = ""

        assert exc.value.messages == {
            "body": [f"String should have at least 1 character{VALUE_FIX}"]
        }
        assert note.body == "text"

    def test_assigning_the_empty_string_to_a_str_with_a_default_raises(
        self, test_domain
    ):
        class Member(Aggregate):
            nickname: str = "anon"

        test_domain.register(Member)
        test_domain.init(traverse=False)
        member = Member()

        with pytest.raises(ValidationError) as exc:
            member.nickname = ""

        assert exc.value.messages == {
            "nickname": [f"String should have at least 1 character{VALUE_FIX}"]
        }
        assert member.nickname == "anon"


class TestAnEmptyStringDefault:
    def test_nick_with_an_empty_default_raises_naming_nick_and_the_lift(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Member(Aggregate):
                nick: str = ""

        message = str(exc.value)
        assert "`nick`" in message
        assert 'field(default="", min_length=0)' in message

    @pytest.mark.parametrize(
        "declaration",
        [
            field(default=""),
            field(default="", sanitize=True),
            field(default="", max_length=5),
        ],
        ids=["default", "sanitize", "max_length"],
    )
    def test_an_empty_default_in_field_raises_naming_the_lift(self, declaration):
        with pytest.raises(IncorrectUsageError) as exc:

            class Member(Aggregate):
                nick: str = declaration

        assert "add `min_length=0` to the field" in str(exc.value)

    def test_a_subclass_that_sets_an_inherited_str_to_the_empty_string_raises(self):
        class Member(Aggregate):
            nick: str = "anon"

        with pytest.raises(IncorrectUsageError) as exc:

            class Guest(Member):
                nick = ""

        assert "`nick`" in str(exc.value)
        assert "add `min_length=0` to the field" in str(exc.value)

    def test_a_subclass_that_sets_an_inherited_str_to_another_value_builds(
        self, test_domain
    ):
        class Member(Aggregate):
            nick: str = "anon"

        class Guest(Member):
            nick = "guest"

        test_domain.register(Guest)
        test_domain.init(traverse=False)

        assert Guest().nick == "guest"

    def test_nick_with_an_empty_default_and_min_length_zero_holds_the_empty_string(
        self, test_domain
    ):
        class Member(Aggregate):
            nick: str = field(default="", min_length=0)

        test_domain.register(Member)
        test_domain.init(traverse=False)

        assert Member().nick == ""

    def test_nick_str_or_none_with_an_empty_default_builds(self, test_domain):
        class Member(Aggregate):
            nick: str | None = ""

        test_domain.register(Member)
        test_domain.init(traverse=False)

        assert Member().nick == ""

    def test_a_field_spec_with_an_empty_default_builds(self, test_domain):
        class Member(Aggregate):
            title = FieldSpec(str, default="")

        test_domain.register(Member)
        test_domain.init(traverse=False)

        assert Member().title == ""


class TestEachItemOfAListOrSetOfStrRefusesTheEmptyString:
    def test_slots_built_with_an_empty_item_names_item_one(self, test_domain):
        class Calendar(Aggregate):
            slots: list[str]

        test_domain.register(Calendar)
        test_domain.init(traverse=False)

        assert _messages(Calendar, slots=["a", ""]) == {
            "slots": [f"item 1: String should have at least 1 character{ITEM_FIX}"]
        }

    def test_a_list_with_its_own_min_length_names_the_fix_for_an_empty_item(
        self, test_domain
    ):
        class Calendar(Aggregate):
            slots: list[str] = field(min_length=1)

        test_domain.register(Calendar)
        test_domain.init(traverse=False)

        assert _messages(Calendar, slots=[""]) == {
            "slots": [f"item 0: String should have at least 1 character{ITEM_FIX}"]
        }

    def test_an_item_type_with_its_own_min_length_gets_no_fix(self, test_domain):
        class Calendar(Aggregate):
            slots: list[Slot]

        test_domain.register(Calendar)
        test_domain.init(traverse=False)

        assert _messages(Calendar, slots=[""]) == {
            "slots": ["item 0: String should have at least 1 character"]
        }

    def test_tags_with_a_default_factory_built_with_an_empty_item_raises(
        self, test_domain
    ):
        class Post(Aggregate):
            tags: set[str] = field(default_factory=set)

        test_domain.register(Post)
        test_domain.init(traverse=False)

        assert _messages(Post, tags={""}) == {
            "tags": [f"item '': String should have at least 1 character{ITEM_FIX}"]
        }

    def test_tags_built_with_an_empty_item_names_the_item_by_value(self, test_domain):
        class Post(Aggregate):
            tags: set[str]

        test_domain.register(Post)
        test_domain.init(traverse=False)

        assert _messages(Post, tags={"a", "b", ""}) == {
            "tags": [f"item '': String should have at least 1 character{ITEM_FIX}"]
        }

    def test_a_quoted_item_type_refuses_an_empty_item(self, test_domain):
        class Board(Aggregate):
            pinned: list["str"]
            slots: list["str"] = field(default_factory=list)
            tags: set["str"] = field(default_factory=set)

        test_domain.register(Board)
        test_domain.init(traverse=False)

        assert _messages(Board, pinned=[""], slots=[""], tags={""}) == {
            "pinned": [f"item 0: String should have at least 1 character{ITEM_FIX}"],
            "slots": [f"item 0: String should have at least 1 character{ITEM_FIX}"],
            "tags": [f"item '': String should have at least 1 character{ITEM_FIX}"],
        }

    def test_a_list_of_str_or_none_accepts_none_and_empty_items(self, test_domain):
        class Calendar(Aggregate):
            slots: list[str | None]

        test_domain.register(Calendar)
        test_domain.init(traverse=False)

        assert Calendar(slots=["a", None]).slots == ["a", None]
        assert Calendar(slots=[""]).slots == [""]

    def test_a_dict_of_str_accepts_an_empty_key_and_value(self, test_domain):
        class Glossary(Aggregate):
            terms: dict[str, str]

        test_domain.register(Glossary)
        test_domain.init(traverse=False)

        assert Glossary(terms={"": ""}).terms == {"": ""}


class TestACollectionWithNoDefaultRefusesTheEmptyValue:
    @pytest.mark.parametrize(
        "name, empty",
        [("slots", []), ("labels", set()), ("meta", {})],
    )
    def test_each_collection_built_empty_raises_naming_that_field(
        self, test_domain, name, empty
    ):
        class Board(Aggregate):
            slots: list[str]
            labels: set[str]
            meta: dict[str, int]

        test_domain.register(Board)
        test_domain.init(traverse=False)
        values = {"slots": ["a"], "labels": {"a"}, "meta": {"a": 1}}

        assert list(_messages(Board, **{**values, name: empty})) == [name]

    def test_slots_with_min_length_zero_holds_the_empty_list(self, test_domain):
        class Calendar(Aggregate):
            slots: list[str] = field(min_length=0)

        test_domain.register(Calendar)
        test_domain.init(traverse=False)

        assert Calendar(slots=[]).slots == []

    def test_tags_with_a_default_factory_holds_the_empty_list(self, test_domain):
        class Post(Aggregate):
            tags: list[str] = field(default_factory=list)

        test_domain.register(Post)
        test_domain.init(traverse=False)

        assert Post().tags == []
        assert Post(tags=[]).tags == []

    def test_a_list_or_none_with_a_none_default_accepts_the_empty_list(
        self, test_domain
    ):
        class Calendar(Aggregate):
            slots: list[str] | None = None

        test_domain.register(Calendar)
        test_domain.init(traverse=False)

        assert Calendar(slots=[]).slots == []

    def test_a_list_or_none_with_no_default_refuses_the_empty_list_and_accepts_none(
        self, test_domain
    ):
        class Calendar(Aggregate):
            slots: list[str] | None

        test_domain.register(Calendar)
        test_domain.init(traverse=False)

        assert "slots" in _messages(Calendar, slots=[])
        assert Calendar(slots=None).slots is None

    def test_a_free_form_dict_with_no_default_refuses_the_empty_dict(self, test_domain):
        class Document(Aggregate):
            payload: dict[str, Any]

        test_domain.register(Document)
        test_domain.init(traverse=False)

        assert "payload" in _messages(Document, payload={})
        assert Document(payload={"a": 1}).payload == {"a": 1}

    def test_a_free_form_dict_declared_with_ellipsis_refuses_the_empty_dict(
        self, test_domain
    ):
        class Document(Aggregate):
            payload: dict[str, Any] = ...

        test_domain.register(Document)
        test_domain.init(traverse=False)

        assert "payload" in _messages(Document, payload={})
        assert Document(payload={"a": 1}).payload == {"a": 1}

    def test_a_free_form_dict_or_none_with_no_default_refuses_the_empty_dict(
        self, test_domain
    ):
        class Document(Aggregate):
            payload: dict[str, Any] | None

        test_domain.register(Document)
        test_domain.init(traverse=False)

        assert "payload" in _messages(Document, payload={})
        assert Document(payload=None).payload is None

    def test_a_free_form_dict_or_none_with_a_none_default_accepts_the_empty_dict(
        self, test_domain
    ):
        class Document(Aggregate):
            payload: dict[str, Any] | None = None

        test_domain.register(Document)
        test_domain.init(traverse=False)

        assert Document(payload={}).payload == {}

    def test_a_class_variable_collection_is_no_field(self, test_domain):
        class Document(Aggregate):
            kinds: ClassVar[list[Any]]
            body: str

        test_domain.register(Document)
        test_domain.init(traverse=False)

        assert "kinds" not in Document.model_fields
        assert Document(body="b").body == "b"

    def test_a_required_list_field_spec_holds_the_empty_list(self, test_domain):
        class Calendar(Aggregate):
            slots = FieldSpec(list[str], required=True)

        test_domain.register(Calendar)
        test_domain.init(traverse=False)

        assert Calendar(slots=[]).slots == []
        assert Calendar(slots=["a", ""]).slots == ["a", ""]


class TestAFloorThatRefusesADeclaredValue:
    @pytest.mark.parametrize(
        "declaration, conflict",
        [
            (field(choices=["", "a"]), 'declares the choice `""`'),
            (field(max_length=0), "declares `max_length` as 0"),
        ],
        ids=["empty choice", "max_length zero"],
    )
    def test_a_str_with_no_min_length_raises_naming_the_conflict(
        self, declaration, conflict
    ):
        with pytest.raises(IncorrectUsageError) as exc:

            class Member(Aggregate):
                rank: str = declaration

        assert conflict in str(exc.value)
        assert "add `min_length=0`" in str(exc.value)

    def test_a_list_with_no_default_and_max_length_zero_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Member(Aggregate):
                tags: list[str] = field(max_length=0)

        assert str(exc.value) == (
            "Field `tags` of `Member` declares `max_length` as 0, and with no "
            "`min_length` it refuses an empty value. To allow an empty value, "
            "add `min_length=0`."
        )

    def test_an_empty_choice_with_min_length_zero_holds_the_empty_string(
        self, test_domain
    ):
        class Member(Aggregate):
            rank: str = field(choices=["", "a"], min_length=0)

        test_domain.register(Member)
        test_domain.init(traverse=False)

        assert Member(rank="").rank == ""

    def test_a_field_spec_with_an_empty_choice_builds(self, test_domain):
        class Member(Aggregate):
            rank = FieldSpec(str, choices=["", "a"], required=True)

        test_domain.register(Member)
        test_domain.init(traverse=False)

        assert Member(rank="a").rank == "a"


class TestTheSliceGeneratorForms:
    def test_ref_str_and_a_required_bounded_string_each_refuse_the_empty_string(
        self, test_domain
    ):
        class Order(Aggregate):
            ref: str
            code: str = field(max_length=10)

        test_domain.register(Order)
        test_domain.init(traverse=False)

        assert list(_messages(Order, ref="", code="ABC")) == ["ref"]
        assert list(_messages(Order, ref="R1", code="")) == ["code"]


class TestTheIRRecordsTheFloor:
    def test_body_and_slots_carry_one_and_caption_carries_zero(self, test_domain):
        class Note(Aggregate):
            body: str
            slots: list[str]
            caption: str = field(min_length=0)

        test_domain.register(Note)
        test_domain.init(traverse=False)

        fields = IRBuilder(test_domain)._extract_fields(Note)

        assert fields["body"]["min_length"] == 1
        assert fields["slots"]["min_length"] == 1
        assert fields["caption"]["min_length"] == 0
        assert fields["slots"]["content_type"] == "String"

    def test_a_required_list_field_spec_has_no_min_length(self, test_domain):
        class Calendar(Aggregate):
            slots = FieldSpec(list[str], required=True)

        test_domain.register(Calendar)
        test_domain.init(traverse=False)

        fields = IRBuilder(test_domain)._extract_fields(Calendar)

        assert "min_length" not in fields["slots"]


class Holder(Aggregate):
    body: str
    slots: list[str]


class HolderPart(Entity, part_of=Holder):
    body: str
    slots: list[str]


class HolderValue(ValueObject):
    body: str
    slots: list[str]


class HoldThing(Command, part_of=Holder):
    body: str
    slots: list[str]


class ThingHeld(Event, part_of=Holder):
    body: str
    slots: list[str]


class HolderView(Projection):
    holder_id: str = auto(identifier=True)
    body: str
    slots: list[str]


class FindHolder(Query, part_of=HolderView):
    body: str
    slots: list[str]


class HolderFlow(ProcessManager, stream_categories=["test::holder"]):
    body: str
    slots: list[str]

    @handle(ThingHeld, start=True, correlate="body")
    def on_held(self, event: ThingHeld) -> None:
        pass


_KINDS = [
    (Holder, {}),
    (HolderPart, {}),
    (HolderValue, {}),
    (HoldThing, {}),
    (ThingHeld, {}),
    (HolderView, {"holder_id": "h1"}),
    (FindHolder, {}),
    (HolderFlow, {}),
]


_MUTABLE_KINDS = [
    (Holder, {}),
    (HolderPart, {}),
    (HolderView, {"holder_id": "h1"}),
    (HolderFlow, {}),
]


def _kind_id(value) -> str:
    return getattr(value, "__name__", "")


class TestTheRuleHoldsOnEveryElementKind:
    @pytest.fixture(autouse=True)
    def register(self, test_domain):
        for cls in (
            Holder,
            HolderPart,
            HolderValue,
            HoldThing,
            ThingHeld,
            HolderView,
            FindHolder,
            HolderFlow,
        ):
            test_domain.register(cls)
        test_domain.init(traverse=False)

    @pytest.mark.parametrize("cls, extra", _KINDS, ids=_kind_id)
    def test_an_empty_body_raises_naming_body(self, cls, extra):
        assert list(_messages(cls, body="", slots=["a"], **extra)) == ["body"]

    @pytest.mark.parametrize("cls, extra", _KINDS, ids=_kind_id)
    def test_an_empty_slots_raises_naming_slots(self, cls, extra):
        assert list(_messages(cls, body="b", slots=[], **extra)) == ["slots"]

    @pytest.mark.parametrize("cls, extra", _KINDS, ids=_kind_id)
    def test_an_empty_slot_item_names_item_one(self, cls, extra):
        assert _messages(cls, body="b", slots=["a", ""], **extra) == {
            "slots": [f"item 1: String should have at least 1 character{ITEM_FIX}"]
        }

    @pytest.mark.parametrize("cls, extra", _MUTABLE_KINDS, ids=_kind_id)
    def test_assigning_an_empty_slot_item_names_item_one(self, cls, extra):
        built = cls(body="b", slots=["a"], **extra)

        with pytest.raises(ValidationError) as exc:
            built.slots = ["a", ""]

        assert exc.value.messages == {
            "slots": [f"item 1: String should have at least 1 character{ITEM_FIX}"]
        }
        assert built.slots == ["a"]

    @pytest.mark.parametrize("cls, extra", _KINDS, ids=_kind_id)
    def test_non_empty_values_build(self, cls, extra):
        built = cls(body="b", slots=["a"], **extra)
        assert built.body == "b"
        assert built.slots == ["a"]


class SlotsMixin:
    slots: list[str]
    body: str
    meta: dict[str, int]


class Slotted(SlotsMixin, Aggregate):
    pass


class SlottedPart(SlotsMixin, Entity, part_of=Slotted):
    pass


class SlottedValue(SlotsMixin, ValueObject):
    pass


class SlotThing(SlotsMixin, Command, part_of=Slotted):
    pass


class ThingSlotted(SlotsMixin, Event, part_of=Slotted):
    pass


class SlottedView(SlotsMixin, Projection):
    slotted_id: str = auto(identifier=True)


class FindSlotted(SlotsMixin, Query, part_of=SlottedView):
    pass


class SlottedFlow(SlotsMixin, ProcessManager, stream_categories=["test::slotted"]):
    @handle(ThingSlotted, start=True, correlate="body")
    def on_slotted(self, event: ThingSlotted) -> None:
        pass


_MIXIN_KINDS = [
    (Slotted, {}),
    (SlottedPart, {}),
    (SlottedValue, {}),
    (SlotThing, {}),
    (ThingSlotted, {}),
    (SlottedView, {"slotted_id": "s1"}),
    (FindSlotted, {}),
    (SlottedFlow, {}),
]


_MUTABLE_MIXIN_KINDS = [
    (Slotted, {}),
    (SlottedPart, {}),
    (SlottedView, {"slotted_id": "s1"}),
    (SlottedFlow, {}),
]


class TestTheRuleHoldsForAPlainMixinOnEveryElementKind:
    _VALID = {"slots": ["a"], "body": "b", "meta": {"a": 1}}

    @pytest.fixture(autouse=True)
    def register(self, test_domain):
        for cls, _ in _MIXIN_KINDS:
            test_domain.register(cls)
        test_domain.init(traverse=False)

    @pytest.mark.parametrize("cls, extra", _MIXIN_KINDS, ids=_kind_id)
    @pytest.mark.parametrize(
        "change, message",
        [
            (
                {"slots": []},
                f"List should have at least 1 item after validation, not 0{VALUE_FIX}",
            ),
            (
                {"slots": ["a", ""]},
                f"item 1: String should have at least 1 character{ITEM_FIX}",
            ),
            ({"body": ""}, f"String should have at least 1 character{VALUE_FIX}"),
            (
                {"meta": {}},
                f"Dictionary should have at least 1 item after validation, not 0{VALUE_FIX}",
            ),
        ],
        ids=["slots", "slot-item", "body", "meta"],
    )
    def test_an_empty_value_raises_naming_the_field(self, cls, extra, change, message):
        [name] = change

        assert _messages(cls, **{**self._VALID, **extra, **change}) == {name: [message]}

    @pytest.mark.parametrize("cls, extra", _MUTABLE_MIXIN_KINDS, ids=_kind_id)
    def test_assigning_an_empty_body_raises(self, cls, extra):
        built = cls(**self._VALID, **extra)

        with pytest.raises(ValidationError) as exc:
            built.body = ""

        assert exc.value.messages == {
            "body": [f"String should have at least 1 character{VALUE_FIX}"]
        }
        assert built.body == "b"

    @pytest.mark.parametrize("cls, extra", _MIXIN_KINDS, ids=_kind_id)
    def test_non_empty_values_build(self, cls, extra):
        built = cls(**self._VALID, **extra)

        assert (built.slots, built.body, built.meta) == (["a"], "b", {"a": 1})

    def test_the_ir_records_a_min_length_of_one(self, test_domain):
        fields = IRBuilder(test_domain)._extract_fields(Slotted)

        assert fields["body"]["min_length"] == 1
        assert fields["slots"]["min_length"] == 1


class TestAValidatorThatRaisesAPydanticLengthError:
    @pytest.mark.parametrize("context", [None, {"min_length": 1}])
    def test_a_validators_callable_keeps_its_own_text(self, test_domain, context):
        def refuse(value: str) -> None:
            raise PydanticCustomError("string_too_short", "Too few words", context)

        class Essay(Aggregate):
            body: str = field(validators=[refuse])

        test_domain.register(Essay)
        test_domain.init(traverse=False)

        assert _messages(Essay, body="one") == {"body": ["Too few words"]}

    def test_a_field_validator_with_no_context_keeps_its_own_text(self, test_domain):
        with pytest.warns(RemovedInProtean021Warning):

            class Essay(Aggregate):
                body: str

                @field_validator("body")
                @classmethod
                def refuse(cls, value: str) -> str:
                    raise PydanticCustomError("string_too_short", "Too few words")

        test_domain.register(Essay)
        test_domain.init(traverse=False)

        assert _messages(Essay, body="one") == {"body": ["Too few words"]}


_TOO_SHORT = f"String should have at least 1 character{VALUE_FIX}"
_ITEM_TOO_SHORT = f"String should have at least 1 character{ITEM_FIX}"


class TestAPlainMixinFieldWithADefault:
    def test_an_empty_string_default_raises_and_points_at_the_element_class(self):
        class NickMixin:
            nick: str = ""

        with pytest.raises(IncorrectUsageError) as exc:

            class Nicked(NickMixin, Aggregate):
                pass

        assert str(exc.value) == (
            'Field `nick` has the default `""`, and a `str` with no `| None` '
            'refuses `""`. To allow an empty value, declare the field on '
            "`Nicked` with `min_length=0`, as in "
            '`nick: str = field(default="", min_length=0)`.'
        )

    def test_the_suggested_declaration_holds_the_empty_string(self, test_domain):
        class NickMixin:
            nick: str = ""

        class Nicked(NickMixin, Aggregate):
            nick: str = field(default="", min_length=0)

        test_domain.register(Nicked)
        test_domain.init(traverse=False)

        assert Nicked().nick == ""

    def test_defaults_build_with_no_arguments_and_no_warning(self, test_domain):
        class NickMixin:
            nick: str = "n"
            labels: set[str] | None = None
            maybe: str | None = ""

        with warnings.catch_warnings():
            warnings.simplefilter("error")

            class Nicked(NickMixin, Aggregate):
                pass

        test_domain.register(Nicked)
        test_domain.init(traverse=False)
        nicked = Nicked()

        assert (nicked.nick, nicked.labels, nicked.maybe) == ("n", None, "")
        assert _messages(Nicked, nick="") == {"nick": [_TOO_SHORT]}

    def test_a_subclass_of_the_element_keeps_the_floor(self, test_domain):
        class NickMixin:
            nick: str = "n"
            tags: list[str] | None = None

        class Nicked(NickMixin, Aggregate):
            pass

        class Renicked(Nicked):
            pass

        test_domain.register(Renicked)
        test_domain.init(traverse=False)

        assert Renicked().nick == "n"
        assert _messages(Renicked, nick="", tags=[""]) == {
            "nick": [_TOO_SHORT],
            "tags": [f"item 0: {_ITEM_TOO_SHORT}"],
        }

    def test_an_optional_list_accepts_none_and_empty_but_no_empty_item(
        self, test_domain
    ):
        class TagsMixin:
            tags: list[str] | None = None

        class Tagged(TagsMixin, Aggregate):
            pass

        test_domain.register(Tagged)
        test_domain.init(traverse=False)

        assert Tagged(tags=None).tags is None
        assert Tagged(tags=[]).tags == []
        assert _messages(Tagged, tags=[""]) == {"tags": [f"item 0: {_ITEM_TOO_SHORT}"]}

    def test_an_ellipsis_default_declares_a_required_field(self, test_domain):
        class SlotsMixin:
            body: str = ...
            meta: dict[str, Any] = ...

        class Slotted(SlotsMixin, Aggregate):
            pass

        test_domain.register(Slotted)
        test_domain.init(traverse=False)

        assert _messages(Slotted) == {"body": ["is required"], "meta": ["is required"]}
        assert list(_messages(Slotted, body="", meta={})) == ["body", "meta"]

    def test_a_value_the_class_body_assigns_is_the_default(self, test_domain):
        class BodyMixin:
            body: str

        class Note(BodyMixin, Aggregate):
            body = "text"

        test_domain.register(Note)
        test_domain.init(traverse=False)

        assert Note().body == "text"
        assert _messages(Note, body="") == {"body": [_TOO_SHORT]}


class TestWhichClassDeclaresAPlainMixinField:
    def test_the_element_class_replaces_the_mixin_field(self, test_domain):
        class SlotsMixin:
            slots: list[str]

        class Overrides(SlotsMixin, Aggregate):
            slots: list[str] | None = None

        test_domain.register(Overrides)
        test_domain.init(traverse=False)

        assert Overrides().slots is None
        assert Overrides(slots=[]).slots == []

    def test_a_field_function_on_the_element_class_replaces_the_mixin_field(
        self, test_domain
    ):
        class BodyMixin:
            body: str

        class Note(BodyMixin, Aggregate):
            body: str | None = field(default=None)

        test_domain.register(Note)
        test_domain.init(traverse=False)

        assert Note(body="").body == ""

    @pytest.mark.parametrize("strict_first", [True, False])
    def test_the_first_of_two_mixins_declares_the_field(
        self, test_domain, strict_first
    ):
        class Strict:
            body: str

        class Loose:
            body: str | None

        bases = (Strict, Loose) if strict_first else (Loose, Strict)

        class Note(*bases, Aggregate):
            pass

        test_domain.register(Note)
        test_domain.init(traverse=False)

        if strict_first:
            assert _messages(Note, body="") == {"body": [_TOO_SHORT]}
        else:
            assert Note(body="").body == ""

    @pytest.mark.parametrize("mixin_first", [True, False])
    def test_the_first_of_a_mixin_and_a_base_element_decides_the_floor(
        self, test_domain, mixin_first
    ):
        class BodyMixin:
            body: str

        class Note(Aggregate):
            body: str = field(min_length=0)

        bases = (BodyMixin, Note) if mixin_first else (Note, BodyMixin)

        class Memo(*bases):
            pass

        test_domain.register(Memo)
        test_domain.init(traverse=False)

        if mixin_first:
            assert _messages(Memo, body="") == {"body": [_TOO_SHORT]}
        else:
            assert Memo(body="").body == ""

    def test_a_mixin_default_before_a_base_element_declares_the_field(
        self, test_domain
    ):
        class BodyMixin:
            body: str = "text"

        class Note(Aggregate):
            body: str = field(min_length=0)

        class Memo(BodyMixin, Note):
            pass

        test_domain.register(Memo)
        test_domain.init(traverse=False)

        assert Memo().body == "text"
        assert _messages(Memo, body="") == {"body": [_TOO_SHORT]}

    def test_a_private_name_and_a_class_variable_are_no_fields(self, test_domain):
        class KindMixin:
            _note: str = ""
            kind: ClassVar[str] = ""

        class Kinded(KindMixin, Aggregate):
            pass

        test_domain.register(Kinded)
        test_domain.init(traverse=False)

        assert Kinded.kind == ""
        assert Kinded()._note == ""
        assert set(Kinded.model_fields) == {"id"}

    def test_an_optional_field_call_on_the_mixin_gets_no_floor(self, test_domain):
        class BodyMixin:
            body: str | None = field(default=None)

        class Note(BodyMixin, Aggregate):
            pass

        test_domain.register(Note)
        test_domain.init(traverse=False)

        assert Note(body="").body == ""

    def test_a_field_call_on_the_mixin_gets_the_floor(self, test_domain):
        class BodyMixin:
            body: str = field()
            caption: str = field(default="", min_length=0)

        class Note(BodyMixin, Aggregate):
            pass

        test_domain.register(Note)
        test_domain.init(traverse=False)

        assert _messages(Note, body="") == {"body": [_TOO_SHORT]}
        assert Note(body="a").caption == ""

    def test_a_list_of_a_class_declared_later_refuses_the_empty_list(self, test_domain):
        test_domain.register(Shipment)
        test_domain.register(Parcel)
        test_domain.init(traverse=False)

        assert _messages(Shipment, parcels=[]) == {
            "parcels": [
                f"List should have at least 1 item after validation, not 0{VALUE_FIX}"
            ]
        }
        parcel = Parcel(weight=1)
        assert Shipment(parcels=[parcel]).parcels == [parcel]


class ParcelsMixin:
    parcels: list["Parcel"]


class Shipment(ParcelsMixin, Aggregate):
    pass


class Parcel(ValueObject):
    weight: int
