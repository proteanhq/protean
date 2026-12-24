import datetime as dt
import warnings
from typing import Any

import pytest
from pydantic import BaseModel

from protean import (
    Aggregate,
    Command,
    Entity,
    Event,
    ProcessManager,
    Projection,
    Query,
    ValueObject,
    handle,
)
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    ValidationError,
)
from protean.fields import HasMany, String, auto, field, timestamp
from protean.fields.mixins import NOT_PROVIDED, FieldCacheMixin, FieldDescriptorMixin
from tests.field.mixin_declarations import MisspeltMixin, RatedMixin, Rating


class MockState:
    def __init__(self, initial_cache=None):
        self.fields_cache = initial_cache or {}


class MockInstance:
    def __init__(self, initial_cache=None):
        self.state_ = MockState(initial_cache)


class TestMixin(FieldCacheMixin):
    def get_cache_name(self):
        return "test_cache"


class TestFieldCacheMixin:
    def test_get_cache_name_raises_not_implemented_error(self):
        mixin = FieldCacheMixin()

        with pytest.raises(NotImplementedError):
            mixin.get_cache_name()

    def test_get_cached_value_with_default_when_key_not_found(self):
        mixin = TestMixin()
        instance = MockInstance()
        default_value = "default_test_value"

        result = mixin.get_cached_value(instance, default=default_value)
        assert result == default_value

    def test_get_cached_value_raises_key_error_when_no_default(self):
        mixin = TestMixin()
        instance = MockInstance()

        with pytest.raises(KeyError):
            mixin.get_cached_value(instance)

    def test_is_cached_returns_true_when_key_exists(self):
        mixin = TestMixin()
        instance = MockInstance({"test_cache": "cached_value"})

        assert mixin.is_cached(instance) is True

    def test_is_cached_returns_false_when_key_not_exists(self):
        mixin = TestMixin()
        instance = MockInstance()

        assert mixin.is_cached(instance) is False

    def test_set_cached_value_sets_value_in_cache(self):
        mixin = TestMixin()
        instance = MockInstance()
        test_value = "test_cached_value"

        mixin.set_cached_value(instance, test_value)

        assert instance.state_.fields_cache["test_cache"] == test_value

    def test_delete_cached_value_removes_value_from_cache(self):
        mixin = TestMixin()
        instance = MockInstance({"test_cache": "cached_value"})

        mixin.delete_cached_value(instance)

        assert "test_cache" not in instance.state_.fields_cache

    def test_delete_cached_value_handles_missing_key(self):
        mixin = TestMixin()
        instance = MockInstance()

        mixin.delete_cached_value(instance)

        assert len(instance.state_.fields_cache) == 0


class TestFieldDescriptorMixin:
    def test_get_raises_not_implemented_error(self):
        mixin = FieldDescriptorMixin()

        with pytest.raises(NotImplementedError):
            mixin.__get__(None, None)

    def test_set_raises_not_implemented_error(self):
        mixin = FieldDescriptorMixin()

        with pytest.raises(NotImplementedError):
            mixin.__set__(None, None)

    def test_delete_raises_not_implemented_error(self):
        mixin = FieldDescriptorMixin()

        with pytest.raises(NotImplementedError):
            mixin.__delete__(None)

    def test_field_descriptor_mixin_init(self):
        mixin = FieldDescriptorMixin(description="Test field", referenced_as="test_ref")

        assert mixin.field_name is None
        assert mixin.attribute_name is None
        assert mixin.description == "Test field"
        assert mixin.referenced_as == "test_ref"

    def test_field_descriptor_mixin_set_name(self):
        mixin = FieldDescriptorMixin()

        class DummyEntity:
            pass

        mixin.__set_name__(DummyEntity, "test_field")

        assert mixin.field_name == "test_field"
        assert mixin.attribute_name == "test_field"
        assert mixin._entity_cls == DummyEntity

    def test_field_descriptor_mixin_get_attribute_name_with_referenced_as(self):
        mixin = FieldDescriptorMixin(referenced_as="custom_name")
        mixin.field_name = "original_name"

        assert mixin.get_attribute_name() == "custom_name"

    def test_field_descriptor_mixin_get_attribute_name_without_referenced_as(self):
        mixin = FieldDescriptorMixin()
        mixin.field_name = "original_name"

        assert mixin.get_attribute_name() == "original_name"


class TestNOT_PROVIDED:
    def test_not_provided_is_unique_object(self):
        assert NOT_PROVIDED is not None
        assert NOT_PROVIDED is not False
        assert NOT_PROVIDED != ""
        assert NOT_PROVIDED != 0
        assert NOT_PROVIDED != []
        assert NOT_PROVIDED != {}

        from protean.fields.mixins import NOT_PROVIDED as NOT_PROVIDED_2

        assert NOT_PROVIDED is NOT_PROVIDED_2


class TagsMixin:
    tags: list[str] = field(default_factory=lambda: ["x"])
    note: str = field(default="hi", max_length=5)


class NoteMixin:
    note: str = field(default="hi", max_length=5)


class Tagged(TagsMixin, Aggregate):
    pass


class TaggedEntity(TagsMixin, Entity):
    pass


class TaggedEvent(TagsMixin, Event):
    pass


class TaggedCommand(TagsMixin, Command):
    pass


class TaggedValue(TagsMixin, ValueObject):
    pass


class TaggedProjection(TagsMixin, Projection):
    pass


class TaggedQuery(TagsMixin, Query):
    pass


class TaggingStarted(Event):
    order_id: str


class TaggedProcess(TagsMixin, ProcessManager):
    order_id: str | None = None

    @handle(TaggingStarted, start=True, correlate="order_id")
    def on_started(self, event):
        self.order_id = event.order_id


class PlainlyTagged(TagsMixin, BaseModel):
    pass


class Slot(Entity):
    name: str


class SlotsMixin:
    slots: list[Slot] = field(default_factory=list, max_length=2)


class QuotedSlotsMixin:
    slots: "list[LateSlot]" = field(default_factory=list)  # noqa: F821


_TOO_LONG = {"note": ["String should have at most 5 characters"]}
_EMPTY = {"note": ["String should have at least 1 character"]}


@pytest.fixture
def register(test_domain):
    """Return a function that registers ``cls``, with its options, and initializes the domain."""

    def _register(cls, **options):
        test_domain.register(cls, **options)
        test_domain.init(traverse=False)
        return cls

    return _register


@pytest.fixture(
    params=[
        Tagged,
        TaggedEntity,
        TaggedEvent,
        TaggedCommand,
        TaggedValue,
        TaggedProjection,
        TaggedQuery,
        TaggedProcess,
    ],
    ids=lambda cls: cls.__name__,
)
def tagged_cls(request, test_domain):
    owner_options = {
        TaggedEntity: {"part_of": Tagged},
        TaggedEvent: {"part_of": Tagged},
        TaggedCommand: {"part_of": Tagged},
        TaggedQuery: {"part_of": TaggedProjection},
        TaggedProcess: {"stream_categories": ["tagged"]},
    }
    test_domain.register(Tagged)
    test_domain.register(TaggedProjection)
    test_domain.register(TaggingStarted, part_of=Tagged)
    if request.param not in (Tagged, TaggedProjection):
        test_domain.register(request.param, **owner_options.get(request.param, {}))
    test_domain.init(traverse=False)
    return request.param


class TestFieldCallOnAPlainMixin:
    def test_each_instance_gets_its_own_default(self, tagged_cls):
        first, second = tagged_cls(), tagged_cls()

        assert first.tags == ["x"]
        assert first.note == "hi"
        assert first.tags is not second.tags

    def test_the_constructor_applies_the_options(self, tagged_cls):
        with pytest.raises(ValidationError) as exc:
            tagged_cls(note="toolongvalue")

        assert exc.value.messages == _TOO_LONG

    @pytest.mark.parametrize(
        "tagged_cls",
        [Tagged, TaggedEntity, TaggedProjection, TaggedProcess],
        indirect=True,
    )
    def test_an_assignment_applies_the_options(self, tagged_cls):
        element = tagged_cls()

        with pytest.raises(ValidationError) as exc:
            element.note = "toolongvalue"

        assert exc.value.messages == _TOO_LONG
        assert element.note == "hi"

    def test_the_fields_keep_the_mixin_order(self, register):
        class Dated(TagsMixin, Aggregate):
            day: str

        dated = register(Dated)(day="Monday")

        assert list(dated.to_dict().items())[:3] == [
            ("tags", ["x"]),
            ("note", "hi"),
            ("day", "Monday"),
        ]

    def test_a_subclass_keeps_the_default_and_the_options(self, register):
        with warnings.catch_warnings():
            warnings.simplefilter("error")

            class Parent(TagsMixin, Aggregate):
                pass

            class Child(Parent):
                title: str = "t"

        register(Child)

        assert Child().tags == ["x"]
        assert Child().note == "hi"
        with pytest.raises(ValidationError) as exc:
            Child(note="toolongvalue")
        assert exc.value.messages == _TOO_LONG

    def test_a_later_mixin_and_the_class_each_add_fields(self, register):
        class ColorMixin:
            color: str = field(default="red")

        class Both(NoteMixin, ColorMixin, Aggregate):
            size: int = 1

        both = register(Both)()

        assert (both.note, both.color, both.size) == ("hi", "red", 1)

    def test_a_validator_runs(self, register):
        def refuse_shouting(value):
            if value.isupper():
                raise ValueError("no capitals")

        class QuietMixin:
            note: str = field(default="hi", validators=[refuse_shouting])

        class Quiet(QuietMixin, Aggregate):
            pass

        with pytest.raises(ValidationError) as exc:
            register(Quiet)(note="HI")

        assert exc.value.messages == {"note": ["no capitals"]}

    def test_the_field_gets_the_free_form_json_check(self, register):
        class MetaMixin:
            meta: dict[str, Any] = field(default_factory=dict)

        class Described(MetaMixin, Aggregate):
            pass

        with pytest.raises(ValidationError) as exc:
            register(Described)(meta={"a": object()})

        assert list(exc.value.messages) == ["meta"]


class TestWhichDeclarationAnElementTakes:
    def test_the_class_annotation_with_field_replaces_the_mixin_field(self, register):
        class Own(NoteMixin, Aggregate):
            note: str = field(default="longer value", max_length=20)

        assert register(Own)().note == "longer value"

    def test_a_bare_class_annotation_makes_the_field_required(self, register):
        class Own(NoteMixin, Aggregate):
            note: str

        with pytest.raises(ValidationError) as exc:
            register(Own)()

        assert exc.value.messages == {"note": ["is required"]}
        assert Own(note="toolongvalue").note == "toolongvalue"

    def test_the_first_of_two_mixins_wins(self, register):
        class LongNoteMixin:
            note: str = field(default="longer value", max_length=20)

        class Memo(LongNoteMixin, NoteMixin, Aggregate):
            pass

        assert register(Memo)().note == "longer value"

    def test_a_bare_annotation_before_a_field_call_wins(self, register):
        class BareMixin:
            note: str

        class Memo(BareMixin, NoteMixin, Aggregate):
            pass

        register(Memo)

        assert Memo(note="toolongvalue").note == "toolongvalue"
        with pytest.raises(ValidationError) as exc:
            Memo(note="")
        assert exc.value.messages == _EMPTY
        with pytest.raises(ValidationError) as exc:
            Memo()
        assert exc.value.messages == {"note": ["is required"]}

    @pytest.mark.parametrize("mixin_first", [True, False])
    def test_the_first_of_a_mixin_and_a_base_element_wins(self, register, mixin_first):
        class Base(Aggregate):
            note: str = field(default="base value", max_length=20)

        bases = (NoteMixin, Base) if mixin_first else (Base, NoteMixin)

        class Memo(*bases):
            pass

        assert register(Memo)().note == ("hi" if mixin_first else "base value")

    def test_a_plain_value_replaces_the_default_and_keeps_the_options(self, register):
        class Renamed(NoteMixin, Aggregate):
            note = "yo"

        class Untouched(NoteMixin, Aggregate):
            pass

        register(Renamed)
        register(Untouched)

        assert Renamed().note == "yo"
        assert Untouched().note == "hi"
        with pytest.raises(ValidationError) as exc:
            Renamed(note="toolongvalue")
        assert exc.value.messages == _TOO_LONG

    def test_a_plain_value_replaces_a_default_factory(self, register):
        class CodeMixin:
            code: str = field(default_factory=lambda: "made", max_length=5)

        class Coded(CodeMixin, Aggregate):
            code = "set"

        assert register(Coded)().code == "set"
        with pytest.raises(ValidationError) as exc:
            Coded(code="toolongvalue")
        assert exc.value.messages == {"code": _TOO_LONG["note"]}

    def test_a_plain_value_that_the_options_refuse_raises(self):
        with pytest.raises(IncorrectUsageError, match="Field `note` has the default"):

            class Renamed(NoteMixin, Aggregate):
                note = "toolongvalue"

    def test_an_ellipsis_on_a_mixin_subclass_removes_the_default(self, register):
        class RequiredNoteMixin(NoteMixin):
            note = ...

        class Required(RequiredNoteMixin, Aggregate):
            pass

        with pytest.raises(ValidationError) as exc:
            register(Required)()
        assert exc.value.messages == {"note": ["is required"]}
        with pytest.raises(ValidationError) as exc:
            Required(note="toolongvalue")
        assert exc.value.messages == _TOO_LONG

    def test_a_plain_value_on_a_mixin_subclass_replaces_the_default(self, register):
        class WarmNoteMixin(NoteMixin):
            note = "hey"

        class Memo(WarmNoteMixin, Aggregate):
            pass

        assert register(Memo)().note == "hey"
        with pytest.raises(ValidationError) as exc:
            Memo(note="toolongvalue")
        assert exc.value.messages == _TOO_LONG

    def test_a_field_function_in_the_class_body_replaces_the_mixin_field(
        self, register
    ):
        class Memo(NoteMixin, Aggregate):
            note = String(default="longer value", max_length=20)

        assert register(Memo)().note == "longer value"

    def test_a_field_function_in_the_class_body_takes_no_mixin_default_or_option(
        self, register
    ):
        class Memo(NoteMixin, Aggregate):
            note = String(max_length=20)

        assert register(Memo)().note is None
        assert Memo(note="longer value").note == "longer value"

    def test_a_field_call_with_no_annotation_raises(self):
        class Unannotated(NoteMixin):
            note = field(default="yo")

        with pytest.raises(IncorrectUsageError) as exc:

            class Memo(Unannotated, Aggregate):
                pass

        assert str(exc.value) == (
            "Field `note` is declared with `field()` and has no type annotation. "
            "Annotate it with its type, as in `note: str = field()`."
        )

    def test_a_field_named_after_a_pydantic_method_keeps_its_default(self, register):
        class SchemaMixin:
            schema: str = field(default="v1")

        class Versioned(Aggregate, SchemaMixin):
            pass

        assert register(Versioned)().schema == "v1"

    def test_a_mixin_that_a_pydantic_model_holds_stays_as_it_was(self):
        class Element(PlainlyTagged, Aggregate):
            pass

        declared = vars(TagsMixin)["note"]
        assert PlainlyTagged.model_fields["note"].default is declared
        assert Element.model_fields["note"].default is declared
        assert Element.model_fields["note"].metadata == []


class TestRefusedMixinDeclarations:
    @pytest.mark.parametrize(
        ("annotation", "default", "message"),
        [
            (str, "", 'Field `note` has the default `""`'),
            (list[str], [], "Field `note` has the mutable default `\\[\\]`"),
        ],
        ids=["empty", "mutable"],
    )
    def test_a_refused_default_raises(self, annotation, default, message):
        class BadMixin:
            note: annotation = field(default=default)

        with pytest.raises(IncorrectUsageError, match=message):

            class Memo(BadMixin, Aggregate):
                pass

    def test_an_illegal_annotation_names_the_element(self):
        class BadMixin:
            pair: tuple[int, int] = field()

        with pytest.raises(IncorrectUsageError, match="`Memo`"):

            class Memo(BadMixin, Aggregate):
                pass


class TestIdentifierOnAPlainMixin:
    def test_it_is_the_only_identifier(self, register):
        class CodeMixin:
            code: str = field(identifier=True)

        class Coded(CodeMixin, Aggregate):
            pass

        coded = register(Coded)(code="a")

        assert list(Coded.model_fields) == ["code"]
        assert coded == Coded(code="a")

    def test_a_value_object_raises(self):
        class CodeMixin:
            code: str = field(identifier=True)

        with pytest.raises(IncorrectUsageError, match="identifier"):

            class Coded(CodeMixin, ValueObject):
                pass


class TestOtherDeclarationsOnAPlainMixin:
    def test_auto_and_timestamp_fill_their_fields(self, register):
        class StampMixin:
            code: str = auto(identifier=True)
            created_at: dt.datetime = timestamp(on="create")

        class Stamped(StampMixin, Aggregate):
            pass

        register(Stamped)
        first, second = Stamped(), Stamped()

        assert list(Stamped.model_fields) == ["code", "created_at"]
        assert first.code != second.code
        assert isinstance(first.created_at, dt.datetime)

    def test_auto_with_no_annotation_names_auto(self):
        class CodeMixin:
            code: str = auto()

        class Unannotated(CodeMixin):
            code = auto()

        with pytest.raises(IncorrectUsageError, match=r"declared with `auto\(\)`"):

            class Coded(Unannotated, Aggregate):
                pass


class TestChildEntitiesOnAPlainMixin:
    def test_the_annotation_builds_a_child_entity_field(self, test_domain):
        class Calendar(SlotsMixin, Aggregate):
            title: str = "t"

        assert isinstance(vars(Calendar)["slots"], HasMany)

        test_domain.register(Calendar)
        test_domain.register(Slot, part_of=Calendar)
        test_domain.init(traverse=False)

        calendar = Calendar()
        calendar.slots = [Slot(name="a")]
        calendar.add_slots(Slot(name="b"))

        assert list(Calendar.model_fields) == ["title", "id"]
        assert [slot.name for slot in calendar.slots] == ["a", "b"]
        with pytest.raises(ValidationError) as exc:
            calendar.add_slots(Slot(name="c"))
        assert exc.value.messages == {"slots": ["should have at most 2 items"]}

    def test_a_subclass_inherits_the_child_entity_field(self):
        class Calendar(SlotsMixin, Aggregate):
            pass

        class Weekly(Calendar):
            week: int = 1

        assert isinstance(vars(Calendar)["slots"], HasMany)
        assert list(Weekly.model_fields) == ["id", "week"]
        assert "slots" not in Weekly.__class_vars__

    def test_two_elements_get_their_own_child_entity_field(self):
        class First(SlotsMixin, Aggregate):
            pass

        class Second(SlotsMixin, Aggregate):
            pass

        assert vars(First)["slots"] is not vars(Second)["slots"]

    def test_a_quoted_child_entity_resolves_at_init(self, test_domain):
        class Calendar(QuotedSlotsMixin, Aggregate):
            title: str = "t"

        class LateSlot(Entity):
            name: str

        test_domain.register(Calendar)
        test_domain.register(LateSlot, part_of=Calendar)
        test_domain.init(traverse=False)

        class Weekly(Calendar):
            week: int = 1

        calendar = Calendar(slots=[LateSlot(name="a")])

        assert [slot.name for slot in calendar.slots] == ["a"]
        assert "slots" not in Calendar.model_fields
        assert "slots" not in Weekly.model_fields


class TestMixinInAnotherModule:
    def test_a_quoted_annotation_resolves_in_the_mixin_module(self, register):
        class Film(RatedMixin, Aggregate):
            pass

        film = register(Film)(rating="good", scores=["3"])

        assert Film().rating is None
        assert film.rating is Rating.GOOD
        assert film.scores == [3]

    def test_a_name_that_never_resolves_raises_at_init(self, test_domain):
        class Film(MisspeltMixin, Aggregate):
            pass

        test_domain.register(Film)

        with pytest.raises(ConfigurationError, match="undefined `Raiting`"):
            test_domain.init(traverse=False)
