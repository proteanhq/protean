"""The empty-value rule on a field that an element takes from a plain mixin."""

from typing import Annotated, Any, Generic, TypeVar, Union

import pytest
from pydantic import BaseModel, StringConstraints, field_validator

from protean import Aggregate, Entity, Projection, Query, ValueObject
from protean._deprecation import RemovedInProtean021Warning
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import FieldSpec, field
from protean.ir.builder import IRBuilder
from tests.field.empty_value_future_note import FutureItem, FutureLine
from tests.support.empty_value_texts import ITEM_FIX, VALUE_FIX

_TEXT_TOO_SHORT = "String should have at least 1 character"
_TOO_SHORT = f"{_TEXT_TOO_SHORT}{VALUE_FIX}"
_ITEM_TOO_SHORT = f"{_TEXT_TOO_SHORT}{ITEM_FIX}"
_NO_ITEMS = f"List should have at least 1 item after validation, not 0{VALUE_FIX}"

T = TypeVar("T")


class BodyMixin:
    body: str


class TagsMixin:
    tags: list[str]


class EmptyNickMixin:
    nick: str = ""


class NickMixin:
    nick: str = "n"


class Line(ValueObject):
    sku: str


def _messages(cls, **values) -> dict:
    with pytest.raises(ValidationError) as exc:
        cls(**values)
    return exc.value.messages


def _nick_error(element: str) -> str:
    return (
        'Field `nick` has the default `""`, and a `str` with no `| None` '
        'refuses `""`. To allow an empty value, declare the field on '
        f"`{element}` with `min_length=0`, as in "
        '`nick: str = field(default="", min_length=0)`.'
    )


@pytest.fixture
def register(test_domain):
    """Register ``classes``, initialize the domain and return the first class."""

    def _register(*classes):
        for cls in classes:
            test_domain.register(cls)
        test_domain.init(traverse=False)
        return classes[0]

    return _register


class TestAMixinBeforeABaseElementThatHasTheField:
    def test_the_field_keeps_the_default_and_the_maximum_of_the_base(self, register):
        class Note(Aggregate):
            body: str = field(default="abc", max_length=3)

        class Memo(BodyMixin, Note):
            pass

        memo_cls = register(Memo)

        assert memo_cls().body == "abc"
        assert _messages(memo_cls, body="abcd") == {
            "body": ["String should have at most 3 characters"]
        }
        assert _messages(memo_cls, body="") == {"body": [_TOO_SHORT]}

    def test_the_field_keeps_a_higher_minimum_of_the_base(self, register):
        class Note(Aggregate):
            body: str = field(min_length=5)

        class Memo(BodyMixin, Note):
            pass

        assert _messages(register(Memo), body="abc") == {
            "body": ["String should have at least 5 characters"]
        }

    def test_an_optional_field_spec_of_the_base_still_accepts_none(self, register):
        class Note(Aggregate):
            body = FieldSpec(str)

        class Memo(BodyMixin, Note):
            pass

        memo_cls = register(Memo)

        assert memo_cls().body is None
        assert memo_cls(body=None).body is None
        assert _messages(memo_cls, body="") == {"body": [_TOO_SHORT]}

    def test_an_optional_annotation_of_the_base_still_accepts_none(self, register):
        class Note(Aggregate):
            body: str | None = None

        class Memo(BodyMixin, Note):
            pass

        memo_cls = register(Memo)

        assert memo_cls().body is None
        assert _messages(memo_cls, body="") == {"body": [_TOO_SHORT]}

    @pytest.mark.parametrize(
        "declared",
        [
            lambda: field(choices=["", "a"], min_length=0),
            lambda: FieldSpec(str, choices=["", "a"]),
        ],
        ids=["field", "field-spec"],
    )
    def test_a_base_field_with_the_empty_choice_refuses_it(self, register, declared):
        class Note(Aggregate):
            body: str = declared()

        class Memo(BodyMixin, Note):
            pass

        register(Note, Memo)

        assert Note(body="").body == ""
        assert Memo(body="a").body == "a"
        assert _messages(Memo, body="") == {
            "body": [
                f"Value should have at least 1 item after validation, not 0{VALUE_FIX}"
            ]
        }
        assert _messages(Memo, body="b") == {"body": ["Input should be '' or 'a'"]}

    def test_a_base_field_with_number_choices_stays_as_the_base_declares_it(
        self, register
    ):
        class Note(Aggregate):
            body: int = field(choices=[1, 2])

        class Memo(BodyMixin, Note):
            pass

        assert register(Memo)(body=1).body == 1

    def test_a_field_of_another_type_stays_as_the_base_declares_it(self, register):
        class Note(Aggregate):
            body: int

        class Memo(BodyMixin, Note):
            pass

        register(Memo, Note)

        assert Memo(body=3).body == 3
        assert _messages(Memo, body="") == _messages(Note, body="")

    def test_an_empty_default_of_the_base_raises_naming_the_new_element(self):
        class Note(Aggregate):
            nick: str = field(min_length=0, default="")

        class BareNickMixin:
            nick: str

        with pytest.raises(IncorrectUsageError) as exc:

            class Memo(BareNickMixin, Note):
                pass

        assert str(exc.value) == _nick_error("Memo")

    def test_a_list_of_the_base_with_min_length_zero_refuses_empty_values(
        self, register
    ):
        class Note(Aggregate):
            tags: list[str] = field(min_length=0)

        class Memo(TagsMixin, Note):
            pass

        memo_cls = register(Memo)

        assert _messages(memo_cls, tags=[]) == {"tags": [_NO_ITEMS]}
        assert _messages(memo_cls, tags=[""]) == {
            "tags": [f"item 0: {_ITEM_TOO_SHORT}"]
        }
        assert memo_cls(tags=["a"]).tags == ["a"]

    def test_a_list_spec_of_the_base_keeps_its_default_and_refuses_an_empty_item(
        self, register
    ):
        class Note(Aggregate):
            tags = FieldSpec(list[str], default=list)

        class Memo(TagsMixin, Note):
            pass

        memo_cls = register(Memo)

        assert memo_cls().tags == []
        assert _messages(memo_cls, tags=[""]) == {
            "tags": [f"item 0: {_ITEM_TOO_SHORT}"]
        }

    def test_a_list_of_another_item_type_refuses_the_empty_list(self, register):
        class Note(Aggregate):
            tags: list[int] = field(min_length=0)

        class Memo(TagsMixin, Note):
            pass

        memo_cls = register(Memo)

        assert _messages(memo_cls, tags=[]) == {"tags": [_NO_ITEMS]}
        assert memo_cls(tags=[1]).tags == [1]

    @pytest.mark.parametrize(
        "body", ["<!--nothing-->", ""], ids=["empty-once-sanitized", "empty"]
    )
    @pytest.mark.parametrize(
        "declared",
        [
            lambda: field(min_length=0, sanitize=True),
            lambda: FieldSpec(str, sanitize=True),
            lambda: field(min_length=0),
        ],
        ids=["field", "field-spec", "domain-default"],
    )
    def test_a_sanitized_base_field_refuses_a_value_that_sanitizing_empties(
        self, test_domain, register, declared, body
    ):
        pytest.importorskip("bleach")
        test_domain.config["field_defaults"] = {"sanitize": True}

        class Note(Aggregate):
            body: str = declared()

        class Memo(BodyMixin, Note):
            pass

        register(Note, Memo)

        assert Note(body="<!--nothing-->").body == ""
        assert list(_messages(Memo, body=body)) == ["body"]
        assert Memo(body="<!--nothing-->a").body == "a"

    def test_a_maximum_of_zero_on_a_base_string_raises_naming_the_field(self):
        class Note(Aggregate):
            body: str = field(min_length=0, max_length=0)

        with pytest.raises(IncorrectUsageError) as exc:

            class Memo(BodyMixin, Note):
                pass

        assert str(exc.value) == (
            "Field `body` of `Memo` has a `max_length` of 0 from a base class, and "
            "its annotation on `BodyMixin` refuses an empty value. To allow an "
            "empty value, declare the field on `Memo` with `min_length=0`."
        )

    def test_a_maximum_of_zero_on_a_base_list_raises_naming_the_field(self):
        class Note(Aggregate):
            tags: list[str] = field(min_length=0, max_length=0)

        with pytest.raises(IncorrectUsageError, match="Field `tags` of `Memo`"):

            class Memo(TagsMixin, Note):
                pass

    def test_a_maximum_of_zero_in_string_constraints_raises_naming_the_field(self):
        class Named(BaseModel):
            body: Annotated[str, StringConstraints(max_length=0)]

        with pytest.raises(IncorrectUsageError, match="Field `body` of `Memo`"):

            class Memo(BodyMixin, Named, Aggregate):
                pass

    def test_a_base_union_of_other_types_stays_as_the_base_declares_it(self, register):
        class PayloadMixin:
            payload: dict[str, Any] | list[Any]

        class Named(BaseModel):
            payload: int | str

        class Memo(PayloadMixin, Named, Aggregate):
            pass

        memo_cls = register(Memo)

        assert memo_cls(payload=3).payload == 3
        assert memo_cls(payload="").payload == ""

    @pytest.mark.parametrize(
        "annotation",
        [dict[str, Any] | list[Any], Union[dict[str, Any], list[Any]]],  # noqa: UP007
        ids=["bar", "typing-union"],
    )
    def test_a_base_union_of_a_dict_and_a_list_refuses_empty_values(
        self, register, annotation
    ):
        class PayloadMixin:
            payload: dict[str, Any] | list[Any]

        class Named(BaseModel):
            payload: annotation

        class Memo(PayloadMixin, Named, Aggregate):
            pass

        memo_cls = register(Memo)

        assert list(_messages(memo_cls, payload=[])) == ["payload"]
        assert list(_messages(memo_cls, payload={})) == ["payload"]
        assert memo_cls(payload=[1]).payload == [1]

    def test_the_base_keeps_its_own_field(self, register):
        class Note(Aggregate):
            body: str = field(min_length=0)

        class Memo(BodyMixin, Note):
            pass

        note_cls = register(Note, Memo)

        assert note_cls(body="").body == ""

    def test_a_subclass_keeps_the_floor(self, register):
        class Note(Aggregate):
            body: str = field(min_length=0)

        class Memo(BodyMixin, Note):
            pass

        class Submemo(Memo):
            pass

        assert _messages(register(Submemo), body="") == {"body": [_TOO_SHORT]}

    def test_a_value_the_class_body_assigns_keeps_the_floor(self, register):
        class Note(Aggregate):
            body: str = field(min_length=0)

        class Memo(BodyMixin, Note):
            body = "x"

        memo_cls = register(Memo)

        assert memo_cls().body == "x"
        assert _messages(memo_cls, body="") == {"body": [_TOO_SHORT]}

    def test_the_ir_records_a_min_length_of_one(self, test_domain, register):
        class Note(Aggregate):
            body: str = field(min_length=0)

        class Memo(BodyMixin, Note):
            pass

        fields = IRBuilder(test_domain)._extract_fields(register(Memo))

        assert fields["body"] == {
            "kind": "standard",
            "min_length": 1,
            "required": True,
            "type": "String",
        }


class TestAMixinFieldNamedId:
    class IdMixin:
        id: str

    class EmptyIdMixin:
        id: str = ""

    @pytest.mark.parametrize("mixin", [IdMixin, EmptyIdMixin])
    def test_an_aggregate_and_an_entity_generate_the_identifier(self, register, mixin):
        class Note(mixin, Aggregate):
            pass

        class Page(mixin, Entity, part_of=Note):
            pass

        register(Note, Page)

        assert len(Note().id) == 36
        assert len(Page().id) == 36

    def test_an_aggregate_with_another_identifier_builds(self, register):
        class Note(self.IdMixin, Aggregate, auto_add_id_field=False):
            code: str = field(identifier=True, max_length=20)

        note = register(Note)(id="a", code="c")

        assert (note.id, note.code) == ("a", "c")

    def test_a_projection_takes_the_id_as_its_identifier(self, register):
        class NoteView(self.IdMixin, Projection):
            pass

        assert register(NoteView)(id="a").id == "a"

    def test_a_value_object_refuses_an_empty_id(self, register):
        class Ref(self.IdMixin, ValueObject):
            pass

        assert _messages(register(Ref), id="") == {"id": [_TOO_SHORT]}


class TestAMixinThatABaseHolds:
    @pytest.mark.parametrize("mixin", [EmptyNickMixin, NickMixin])
    def test_a_subclass_keeps_the_default_its_base_assigned(self, register, mixin):
        class User(mixin, Aggregate):
            nick = "anon"

        class Admin(User):
            pass

        class Root(Admin):
            pass

        register(User, Admin, Root)

        assert [Admin().nick, Root().nick] == ["anon", "anon"]
        assert _messages(Root, nick="") == {"nick": [_TOO_SHORT]}

    def test_a_subclass_replaces_the_default_its_base_assigned(self, register):
        class User(EmptyNickMixin, Aggregate):
            nick = "anon"

        class Admin(User):
            nick = "root"

        assert register(Admin)().nick == "root"

    def test_a_value_on_a_mixin_before_the_base_replaces_its_default(self, register):
        class User(EmptyNickMixin, Aggregate):
            nick = "anon"

        class RootNick:
            nick = "root"

        class Admin(RootNick, User):
            pass

        assert register(Admin)().nick == "root"

    def test_a_subclass_that_assigns_the_empty_string_raises(self):
        class User(NickMixin, Aggregate):
            pass

        with pytest.raises(IncorrectUsageError) as exc:

            class Admin(User):
                nick = ""

        assert str(exc.value) == _nick_error("Admin")

    def test_a_mixin_that_a_pydantic_model_holds_gets_no_floor(self, register):
        class Named(EmptyNickMixin, BaseModel):
            pass

        class User(Named, Aggregate):
            pass

        class Admin(User):
            pass

        register(User, Admin)

        assert User().nick == ""
        assert Admin().nick == ""


class TestAMixinDefaultThatIsNotAPlainValidValue:
    def test_an_empty_item_in_a_default_raises(self):
        class SlotsMixin:
            slots: list[str] = ("",)

        with pytest.raises(IncorrectUsageError) as exc:

            class Slotted(SlotsMixin, Aggregate):
                pass

        assert str(exc.value) == (
            "Field `slots` has the default `('',)`, which the field rejects: "
            f"{_TEXT_TOO_SHORT}. Pass a value the field accepts."
        )

    @pytest.mark.parametrize("default", [None, 5, ["a"]], ids=["none", "int", "list"])
    def test_an_illegal_or_mutable_default_raises_naming_the_field(self, default):
        class SlotsMixin:
            slots: list[str] = default

        with pytest.raises(IncorrectUsageError, match="Field `slots`"):

            class Slotted(SlotsMixin, Aggregate):
                pass

    def test_a_before_validator_can_make_the_empty_default_legal(self, register):
        with pytest.warns(RemovedInProtean021Warning):

            class Nicked(EmptyNickMixin, Aggregate):
                @field_validator("nick", mode="before")
                @classmethod
                def fill(cls, value):
                    return value or "z"

        assert register(Nicked)().nick == "z"

    def test_a_descriptor_default_is_left_alone(self, register):
        class Marker(str):
            def __set_name__(self, owner, name):
                self.name = name

        class MarkedMixin:
            nick: str = Marker("m")

        class Marked(MarkedMixin, Aggregate):
            pass

        assert register(Marked)(nick="").nick == ""


class TestMixinAnnotations:
    def test_a_private_name_with_a_free_text_annotation_builds(self, register):
        class NotedMixin:
            _note: "free text" = None

        class Noted(NotedMixin, Aggregate):
            pass

        assert set(register(Noted).model_fields) == {"id"}

    def test_a_required_value_object_field_takes_its_value(self, register):
        class LineMixin:
            line: Line

        class Order(LineMixin, Aggregate):
            pass

        order_cls = register(Order, Line)

        assert order_cls(line=Line(sku="a")).line == Line(sku="a")
        assert _messages(order_cls) == {"line": ["is required"]}

    def test_a_value_object_declared_later_takes_its_value(self, register):
        item_cls = register(FutureItem, FutureLine)

        assert item_cls(line=FutureLine(sku="a")).line == FutureLine(sku="a")

    def test_an_optional_list_of_value_objects_refuses_the_empty_list(self, register):
        class LinesMixin:
            lines: list[Line] | None

        class Order(LinesMixin, Aggregate):
            pass

        order_cls = register(Order, Line)

        assert _messages(order_cls, lines=[]) == {"lines": [_NO_ITEMS]}
        assert order_cls(lines=None).lines is None

    def test_a_quoted_item_type_refuses_an_empty_item(self, register):
        class SlotsMixin:
            slots: list["str"]

        class Slotted(SlotsMixin, Aggregate):
            pass

        assert _messages(register(Slotted), slots=[""]) == {
            "slots": [f"item 0: {_ITEM_TOO_SHORT}"]
        }

    def test_a_list_declared_with_ellipsis_refuses_the_empty_list(self, register):
        class SlotsMixin:
            slots: list[str] = ...

        class Slotted(SlotsMixin, Aggregate):
            pass

        assert _messages(register(Slotted), slots=[]) == {"slots": [_NO_ITEMS]}

    def test_a_required_list_refuses_none(self, register):
        class Tagged(TagsMixin, Aggregate):
            pass

        assert _messages(register(Tagged), tags=None) == {
            "tags": ["Input should be a valid list"]
        }

    def test_a_parametrized_generic_query_keeps_the_floor(self):
        class TextMixin:
            body: str = "x"

        class Find(TextMixin, Query[T], Generic[T], abstract=True):
            pass

        assert Find[int]().body == "x"
        assert _messages(Find[int], body="") == {"body": [_TOO_SHORT]}
