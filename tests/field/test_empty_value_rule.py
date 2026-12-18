"""A required ``str`` or collection refuses an empty value (ADR-0050, decision 2)."""

from typing import Any, ClassVar

import pytest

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
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import Identifier, List, String, field
from protean.ir.builder import IRBuilder
from protean.utils.mixins import handle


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
            "body": ["String should have at least 1 character"]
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
            "nickname": ["String should have at least 1 character"]
        }

    def test_nickname_that_sanitizes_to_empty_raises(self, test_domain):
        class Member(Aggregate):
            nickname: str = field(default="anon", sanitize=True)

        test_domain.register(Member)
        test_domain.init(traverse=False)

        # A comment-only input sanitizes to the empty string. bleach keeps
        # ``<b></b>`` as an allowed tag, so that input is not empty after sanitizing.
        assert list(_messages(Member, nickname="<!--nothing-->")) == ["nickname"]
        assert Member(nickname="<!--x-->Ann").nickname == "Ann"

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
            "body": ["String should have at least 1 character"]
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
            "nickname": ["String should have at least 1 character"]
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

    def test_a_string_factory_with_an_empty_default_builds(self, test_domain):
        class Member(Aggregate):
            title = String(default="")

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
            "slots": ["item 1: String should have at least 1 character"]
        }

    def test_tags_with_a_default_factory_built_with_an_empty_item_raises(
        self, test_domain
    ):
        class Post(Aggregate):
            tags: set[str] = field(default_factory=set)

        test_domain.register(Post)
        test_domain.init(traverse=False)

        assert _messages(Post, tags={""}) == {
            "tags": ["item '': String should have at least 1 character"]
        }

    def test_tags_built_with_an_empty_item_names_the_item_by_value(self, test_domain):
        class Post(Aggregate):
            tags: set[str]

        test_domain.register(Post)
        test_domain.init(traverse=False)

        assert _messages(Post, tags={"a", "b", ""}) == {
            "tags": ["item '': String should have at least 1 character"]
        }

    def test_a_quoted_item_type_refuses_an_empty_item(self, test_domain):
        class Board(Aggregate):
            pinned: list["str"]
            slots: list["str"] = field(default_factory=list)
            tags: set["str"] = field(default_factory=set)

        test_domain.register(Board)
        test_domain.init(traverse=False)

        assert _messages(Board, pinned=[""], slots=[""], tags={""}) == {
            "pinned": ["item 0: String should have at least 1 character"],
            "slots": ["item 0: String should have at least 1 character"],
            "tags": ["item '': String should have at least 1 character"],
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

    def test_a_list_factory_with_required_true_holds_the_empty_list(self, test_domain):
        class Calendar(Aggregate):
            slots = List(content_type=String, required=True)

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

    def test_a_string_factory_with_an_empty_choice_builds(self, test_domain):
        class Member(Aggregate):
            rank = String(choices=["", "a"], required=True)

        test_domain.register(Member)
        test_domain.init(traverse=False)

        assert Member(rank="a").rank == "a"


class TestTheSliceGeneratorForms:
    def test_ref_str_and_a_required_bounded_string_each_refuse_the_empty_string(
        self, test_domain
    ):
        class Order(Aggregate):
            ref: str
            code: str = String(required=True, max_length=10)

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

    def test_a_list_factory_with_required_true_has_no_min_length(self, test_domain):
        class Calendar(Aggregate):
            slots = List(content_type=String, required=True)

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
    holder_id = Identifier(identifier=True)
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
            "slots": ["item 1: String should have at least 1 character"]
        }

    @pytest.mark.parametrize("cls, extra", _MUTABLE_KINDS, ids=_kind_id)
    def test_assigning_an_empty_slot_item_names_item_one(self, cls, extra):
        built = cls(body="b", slots=["a"], **extra)

        with pytest.raises(ValidationError) as exc:
            built.slots = ["a", ""]

        assert exc.value.messages == {
            "slots": ["item 1: String should have at least 1 character"]
        }
        assert built.slots == ["a"]

    @pytest.mark.parametrize("cls, extra", _KINDS, ids=_kind_id)
    def test_non_empty_values_build(self, cls, extra):
        built = cls(body="b", slots=["a"], **extra)
        assert built.body == "b"
        assert built.slots == ["a"]
