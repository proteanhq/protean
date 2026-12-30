import datetime as dt
import warnings
from typing import Annotated, Any, ClassVar

import pytest
from pydantic import BaseModel

from protean import (
    Aggregate,
    Command,
    DomainService,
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
from protean.fields import HasMany, Reference, String, auto, field, timestamp
from protean.fields import ValueObject as ValueObjectField
from protean.fields.mixins import NOT_PROVIDED, FieldCacheMixin, FieldDescriptorMixin
from protean.utils import DomainObjects
from protean.utils.globals import current_domain
from protean.utils.reflection import attributes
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


class TaggedOther(TagsMixin, Aggregate):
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


class TaggingStarted(Event, part_of=Tagged):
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


class BareSlotsMixin:
    slots: list[Slot]


class Money(ValueObject):
    amount: int = 1


class MoneyMixin:
    price: Money = field(default=Money(amount=3))


class StartedMixin:
    started_at: dt.datetime = timestamp(on="create")


class WarmNoteMixin(NoteMixin):
    note = "hey"


class PlainNoteMixin:
    note: str = "hi"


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
    test_domain.register(TaggingStarted)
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

    @pytest.mark.parametrize(
        ("tagged_cls", "message"),
        [
            (TaggedEvent, "Event/Command Objects are immutable"),
            (TaggedCommand, "Event/Command Objects are immutable"),
            (TaggedValue, "Value Objects are immutable"),
            (TaggedQuery, "Query objects are immutable"),
        ],
        indirect=["tagged_cls"],
    )
    def test_an_immutable_element_refuses_an_assignment(self, tagged_cls, message):
        element = tagged_cls()

        with pytest.raises(IncorrectUsageError, match=message):
            element.note = "yo"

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

    def test_a_field_after_a_plain_default_on_the_mixin_applies(self, register):
        class CountedMixin:
            count: int = 1
            note: str = field(default="hi", max_length=5)

        class Counted(CountedMixin, Aggregate):
            pass

        counted = register(Counted)()

        assert (counted.count, counted.note) == (1, "hi")
        with pytest.raises(ValidationError) as exc:
            Counted(note="toolongvalue")
        assert exc.value.messages == _TOO_LONG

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
        with warnings.catch_warnings():
            warnings.simplefilter("error")

            class Memo(WarmNoteMixin, Aggregate):
                pass

        assert register(Memo)().note == "hey"
        with pytest.raises(ValidationError) as exc:
            Memo(note="toolongvalue")
        assert exc.value.messages == _TOO_LONG

    def test_another_field_that_shadows_an_attribute_still_warns(self):
        with pytest.warns(UserWarning, match='"schema" in .* shadows an attribute'):

            class Memo(WarmNoteMixin, Aggregate):
                schema: str = field(default="v1")

    @pytest.mark.parametrize("mixin", [WarmNoteMixin, PlainNoteMixin])
    def test_a_class_default_beats_a_value_on_the_mixin(self, register, mixin):
        class Called(mixin, Aggregate):
            note: str = field(default="own")

        class Plain(mixin, Aggregate):
            note: str = "own"

        class Child(Called):
            size: int = 1

        register(Called)
        register(Plain)
        register(Child)

        assert (Called().note, Plain().note, Child().note) == ("own", "own", "own")

    def test_a_class_annotation_with_no_default_beats_a_value_on_the_mixin(
        self, register
    ):
        class Called(WarmNoteMixin, Aggregate):
            note: str = field()

        class Bare(WarmNoteMixin, Aggregate):
            note: str

        class Child(Bare):
            size: int = 1

        for cls in (Called, Bare, Child):
            register(cls)
            with pytest.raises(ValidationError) as exc:
                cls()
            assert exc.value.messages == {"note": ["is required"]}
            assert cls(note="toolongvalue").note == "toolongvalue"

    def test_a_replaced_default_keeps_the_options_that_a_shared_type_refuses(self):
        type Label = Annotated[str, field(description="a label")]

        class LabelMixin:
            note: Label = field(default="hi", description="")

        with pytest.raises(IncorrectUsageError, match="sets `description`"):

            class Memo(LabelMixin, Aggregate):
                note = "yo"

    @pytest.mark.parametrize("value", [dt.datetime(2000, 1, 1, tzinfo=dt.UTC), ...])
    def test_a_plain_value_for_a_timestamp_raises(self, value):
        class FixedMixin(StartedMixin):
            started_at = value

        with pytest.raises(IncorrectUsageError) as exc:

            class Memo(FixedMixin, Aggregate):
                pass

        assert str(exc.value) == (
            f"Field `started_at` of `Memo` gets the plain value `{value!r}`, and "
            "`StartedMixin` declares it with `timestamp()`. Protean fills the field "
            "from the domain clock, so it takes no default. Remove the value, or "
            "annotate `started_at` on `Memo` to declare another field."
        )

    def test_a_plain_value_in_the_class_body_for_a_timestamp_raises(self):
        with pytest.raises(IncorrectUsageError, match="takes no default"):

            class Memo(StartedMixin, Aggregate):
                started_at = "2000-01-01T00:00:00Z"

    def test_a_class_annotation_replaces_a_timestamp(self, register):
        opening = dt.datetime(2000, 1, 1, tzinfo=dt.UTC)

        class Memo(StartedMixin, Aggregate):
            started_at: dt.datetime = opening

        assert register(Memo)().started_at == opening

    def test_a_property_replaces_the_mixin_field(self, register):
        class Memo(NoteMixin, Aggregate):
            @property
            def note(self):
                return "from the property"

        with pytest.raises(ValidationError) as exc:
            register(Memo)()

        assert exc.value.messages == {"note": ["Input should be a valid string"]}

    def test_a_method_raises(self):
        with pytest.raises(IncorrectUsageError, match="Field `note` has the default"):

            class Memo(NoteMixin, Aggregate):
                def note(self):
                    return "from the method"

    @pytest.mark.parametrize("on_base_element", [True, False])
    def test_a_value_object_field_replaces_the_mixin_field(
        self, register, on_base_element
    ):
        if on_base_element:

            class Priced(Aggregate):
                price = ValueObjectField(Money)

            class Item(Priced, MoneyMixin):
                pass

        else:

            class Item(MoneyMixin, Aggregate):
                price = ValueObjectField(Money)

        item = register(Item)()

        assert item.price is None
        item.price = Money(amount=9)
        assert item.price.amount == 9
        assert "price" not in Item.model_fields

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

    def test_a_field_function_in_the_class_body_replaces_a_plain_mixin_default(
        self, register
    ):
        class Memo(PlainNoteMixin, Aggregate):
            note = String()

        class Kept(PlainNoteMixin, Aggregate):
            note = String(default="hi")

        class Needed(PlainNoteMixin, Aggregate):
            note = String(required=True)

        register(Memo)
        register(Kept)
        register(Needed)

        assert (Memo().note, Kept().note) == (None, "hi")
        with pytest.raises(ValidationError) as exc:
            Needed()
        assert exc.value.messages == {"note": ["is required"]}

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

    def test_a_pydantic_model_with_an_element_type_field_stays_as_it_was(self):
        class Kinded(NoteMixin, BaseModel):
            element_type: str = "x"

        assert Kinded.model_fields["note"].default is vars(NoteMixin)["note"]
        assert Kinded.model_fields["element_type"].default == "x"
        assert Kinded(note="yo").element_type == "x"


ClassVariable = ClassVar


class LabelMixin:
    element_type: str = "ab"


class LimitedLabelMixin:
    element_type: str = field(max_length=5)


class BareLabelMixin:
    element_type: str


class AssignedLabelMixin:
    element_type = String()


class Labelled(BaseModel):
    element_type: str = "ab"


class Category(ValueObject):
    type: str = "book"


class TestAFieldNamedElementType:
    every_kind = pytest.mark.parametrize(
        "base",
        [
            Aggregate,
            Entity,
            Event,
            Command,
            ValueObject,
            Projection,
            Query,
            ProcessManager,
        ],
        ids=lambda cls: cls.__name__,
    )
    in_body = "`Book` declares a field named `element_type`"

    @every_kind
    def test_a_field_call_in_the_body_raises(self, base):
        with pytest.raises(IncorrectUsageError, match=self.in_body):

            class Book(base):
                element_type: str = field(max_length=5)

    @every_kind
    def test_a_plain_default_in_the_body_raises(self, base):
        with pytest.raises(IncorrectUsageError, match=self.in_body):

            class Book(base):
                element_type: str = "ab"

    @every_kind
    @pytest.mark.parametrize(
        "mixin",
        [LabelMixin, LimitedLabelMixin, BareLabelMixin, AssignedLabelMixin, Labelled],
        ids=lambda cls: cls.__name__,
    )
    def test_a_field_on_a_mixin_raises(self, base, mixin):
        with pytest.raises(IncorrectUsageError) as exc:

            class Book(mixin, base):
                pass

        assert str(exc.value) == (
            f"`Book` has a base class `{mixin.__name__}` that declares a field "
            f"named `element_type`. Protean stores the element's kind, such as "
            f"aggregate or event, in the class attribute `element_type`. Rename "
            f"the field."
        )

    @pytest.mark.parametrize("base", [Aggregate, Event])
    def test_a_mixin_after_the_element_base_raises(self, base):
        with pytest.raises(IncorrectUsageError, match="a base class `LabelMixin`"):

            class Book(base, LabelMixin):
                pass

    def test_a_field_on_the_base_of_a_mixin_raises(self):
        class Middle(LabelMixin):
            pass

        with pytest.raises(IncorrectUsageError, match="a base class `LabelMixin`"):

            class Book(Middle, Aggregate):
                pass

    @pytest.mark.parametrize("base", [Aggregate, Event])
    def test_a_field_on_an_abstract_element_raises(self, base):
        with pytest.raises(IncorrectUsageError, match=self.in_body):

            class Book(base, abstract=True):
                element_type: str = "ab"

    def test_a_class_variable_does_not_hide_the_field_of_a_mixin(self):
        with pytest.raises(IncorrectUsageError, match="a base class `LabelMixin`"):

            class Book(LabelMixin, Aggregate):
                element_type: ClassVar[DomainObjects] = DomainObjects.AGGREGATE

    @pytest.mark.parametrize("base", [Aggregate, Command])
    def test_a_bare_annotation_raises(self, base):
        with pytest.raises(IncorrectUsageError, match=self.in_body):

            class Book(base):
                element_type: str

    @pytest.mark.parametrize("base", [Aggregate, Command])
    def test_a_field_function_raises(self, base):
        with pytest.raises(IncorrectUsageError, match=self.in_body):

            class Book(base):
                element_type = String()

    @pytest.mark.parametrize("make_field", [String, field])
    def test_a_field_under_a_class_variable_annotation_raises(self, make_field):
        with pytest.raises(IncorrectUsageError, match=self.in_body):

            class Book(Aggregate):
                element_type: ClassVar = make_field()

    def test_a_quoted_annotation_that_does_not_resolve_raises(self):
        with pytest.raises(IncorrectUsageError, match=self.in_body):

            class Book(Aggregate):
                element_type: "LaterKind"  # noqa: F821

    @pytest.mark.parametrize(
        "make_field",
        [lambda: ValueObjectField(Category), lambda: HasMany(Slot)],
        ids=["ValueObject", "HasMany"],
    )
    def test_an_embedded_or_association_field_raises(self, make_field):
        with pytest.raises(IncorrectUsageError, match=self.in_body):

            class Book(Aggregate):
                element_type = make_field()

    def test_a_decorated_plain_class_raises(self, test_domain):
        with pytest.raises(IncorrectUsageError, match=self.in_body):

            @test_domain.aggregate
            class Book:
                element_type: str = "ab"

    def test_a_decorated_plain_class_drops_the_field_of_its_mixin(self, test_domain):
        @test_domain.aggregate
        class Book(LabelMixin):
            pass

        assert "element_type" not in Book.model_fields
        assert Book().element_type == DomainObjects.AGGREGATE

    def test_a_subclass_of_a_class_with_a_link_of_that_name_is_created(
        self, test_domain
    ):
        class Element(Aggregate):
            type: str = field(identifier=True, max_length=9)

        class Kid(Entity, part_of=Element):
            element = Reference("Element")

        test_domain.register(Element)
        test_domain.register(Kid)
        test_domain.init(traverse=False)
        assert "element_type" in vars(Kid)

        class Youngest(Kid):
            pass

        assert "element_type" in attributes(Youngest)

    def test_the_kind_as_a_class_variable_or_plain_value_is_accepted(self, register):
        class Typed(Aggregate):
            element_type: ClassVar[DomainObjects] = DomainObjects.AGGREGATE

        class Quoted(Aggregate):
            element_type: "ClassVar[LaterKind]" = DomainObjects.AGGREGATE  # noqa: F821

        class QuotedAlias(Aggregate):
            element_type: "ClassVariable[DomainObjects]" = DomainObjects.AGGREGATE

        class Marked(Aggregate):
            element_type: Annotated[ClassVar[DomainObjects], "kind"] = (
                DomainObjects.AGGREGATE
            )

        class BodyAlias(Aggregate):
            Kind: ClassVar[Any] = ClassVar[DomainObjects]
            element_type: "Kind" = DomainObjects.AGGREGATE

        class Plain(Aggregate):
            element_type = DomainObjects.AGGREGATE

        for cls in (Typed, Quoted, QuotedAlias, Marked, BodyAlias, Plain):
            assert register(cls)().element_type == DomainObjects.AGGREGATE
            assert "element_type" not in cls.model_fields

    @every_kind
    def test_a_class_variable_alias_local_to_a_function_is_accepted(self, base):
        Kind = ClassVar[DomainObjects]

        class Book(base):
            element_type: "Kind" = base.element_type

        class Novel(Book):
            pass

        for cls in (Book, Novel):
            assert cls.element_type == base.element_type
            assert "element_type" not in cls.model_fields

    @every_kind
    def test_an_annotated_class_variable_alias_in_the_body_is_accepted(self, base):
        class Book(base):
            Kind: ClassVar[Any] = ClassVar[DomainObjects]
            element_type: "Kind" = base.element_type

        class Novel(Book):
            pass

        for cls in (Book, Novel):
            assert cls.element_type == base.element_type
            assert "element_type" not in cls.model_fields

    def test_an_annotated_name_in_the_body_wins_over_a_local_name(self):
        Kind = ClassVar[DomainObjects]  # noqa: F841

        with pytest.raises(IncorrectUsageError, match=self.in_body):

            class Book(Aggregate):
                Kind: ClassVar[type] = str
                element_type: "Kind" = "ab"

    def test_an_annotated_class_variable_alias_on_a_plain_mixin_raises(self):
        class KindMixin:
            Kind: ClassVar[Any] = ClassVar[DomainObjects]
            element_type: "Kind" = DomainObjects.AGGREGATE

        with pytest.raises(IncorrectUsageError, match="a base class `KindMixin`"):

            class Book(KindMixin, Aggregate):
                pass

    def test_a_subclass_where_the_local_alias_is_out_of_reach_raises(self):
        def make_book():
            Kind = ClassVar[DomainObjects]

            class Book(Aggregate):
                element_type: "Kind" = DomainObjects.AGGREGATE

            return Book

        Book = make_book()

        # Pydantic cannot resolve ``Kind`` here, so it would add the field to ``Novel``.
        with pytest.raises(IncorrectUsageError, match="a base class `Book`"):

            class Novel(Book):
                pass

    def test_a_local_name_wins_over_the_name_in_the_module(self):
        ClassVariable = str  # noqa: F841

        with pytest.raises(IncorrectUsageError, match=self.in_body):

            class Book(Aggregate):
                element_type: "ClassVariable" = "ab"

    def test_a_name_in_the_class_body_wins_over_a_local_name(self):
        Kind = ClassVar[DomainObjects]  # noqa: F841

        with pytest.raises(IncorrectUsageError, match=self.in_body):

            class Book(Aggregate):
                class Kind:
                    pass

                element_type: "Kind"

    def test_a_local_class_variable_alias_on_a_plain_mixin_raises(self):
        Kind = ClassVar[DomainObjects]

        class KindMixin:
            element_type: "Kind" = DomainObjects.AGGREGATE

        with pytest.raises(IncorrectUsageError, match="a base class `KindMixin`"):

            class Book(KindMixin, Aggregate):
                pass

    def test_a_value_object_may_store_a_column_of_that_name(self, register):
        class Book(Aggregate):
            element = ValueObjectField(Category)

        class Novel(Book):
            pass

        register(Novel)
        repository = current_domain.repository_for(Novel)
        novel = Novel(element=Category(type="novel"))
        repository.add(novel)

        assert "element_type" in attributes(Novel)
        assert Novel.element_type == DomainObjects.AGGREGATE
        assert repository.get(novel.id).element == Category(type="novel")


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
            code: str = field(identifier=True, max_length=20)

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

    def test_auto_generates_a_value_when_a_mixin_subclass_removes_the_default(
        self, register
    ):
        class CodeMixin:
            code: str = auto()

        class SameCodeMixin(CodeMixin):
            code = ...

        class Coded(SameCodeMixin, Aggregate):
            pass

        register(Coded)

        assert Coded().code != Coded().code

    def test_a_domain_service_leaves_the_declaration_unwrapped(self, test_domain):
        class Renaming(NoteMixin, DomainService, part_of=[Tagged, TaggedOther]):
            def rename(self):
                return "renamed"

        test_domain.register(Tagged)
        test_domain.register(TaggedOther)
        service = test_domain.register(Renaming)
        test_domain.init(traverse=False)

        assert "note" not in vars(service)
        assert not hasattr(service, "note")
        assert service(Tagged(), TaggedOther()).rename() == "renamed"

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
        calendar.slots.append(Slot(name="b"))

        assert list(Calendar.model_fields) == ["title", "id"]
        assert [slot.name for slot in calendar.slots] == ["a", "b"]
        with pytest.raises(ValidationError) as exc:
            calendar.slots.append(Slot(name="c"))
        assert exc.value.messages == {"slots": ["should have at most 2 items"]}

    def test_a_subclass_inherits_the_child_entity_field(self):
        class Calendar(SlotsMixin, Aggregate):
            pass

        class Weekly(Calendar):
            week: int = 1

        assert isinstance(vars(Calendar)["slots"], HasMany)
        assert list(Weekly.model_fields) == ["id", "week"]
        assert "slots" not in Weekly.__class_vars__

    @pytest.mark.parametrize("mixin", [SlotsMixin, BareSlotsMixin])
    @pytest.mark.parametrize("from_subclass", [False, True])
    def test_a_base_element_before_the_mixin_keeps_its_child_entity_field(
        self, test_domain, mixin, from_subclass
    ):
        class Base(Aggregate):
            slots: list[Slot] = field(default_factory=list, max_length=1)

        class Calendar(Base, mixin):
            pass

        class Weekly(Calendar):
            week: int = 1

        owner = Weekly if from_subclass else Calendar
        test_domain.register(owner)
        test_domain.register(Slot, part_of=owner)
        test_domain.init(traverse=False)

        calendar = owner()
        assert calendar.slots == []
        calendar.slots = [Slot(name="a")]

        assert [slot.name for slot in calendar.slots] == ["a"]
        assert "slots" not in owner.model_fields
        with pytest.raises(ValidationError) as exc:
            calendar.slots.append(Slot(name="b"))
        assert exc.value.messages == {"slots": ["should have at most 1 item"]}

    @pytest.mark.parametrize("mixin", [SlotsMixin, BareSlotsMixin])
    def test_has_many_in_the_class_body_replaces_the_mixin_field(
        self, test_domain, mixin
    ):
        class Calendar(mixin, Aggregate):
            slots = HasMany(Slot)

        test_domain.register(Calendar)
        test_domain.register(Slot, part_of=Calendar)
        test_domain.init(traverse=False)

        calendar = Calendar()
        calendar.slots.extend([Slot(name=name) for name in ("a", "b", "c")])

        assert [slot.name for slot in calendar.slots] == ["a", "b", "c"]
        assert "slots" not in Calendar.model_fields

    def test_a_subclass_inherits_a_child_entity_field_with_a_plain_default(self):
        class FirstSlotMixin:
            first_slot: Slot | None

        class Calendar(FirstSlotMixin, Aggregate):
            first_slot: Slot | None = None

        class Weekly(Calendar):
            week: int = 1

        assert "first_slot" not in Calendar.model_fields
        assert "first_slot" not in Weekly.model_fields

    def test_a_class_variable_beside_a_child_entity_field_stays_one(self):
        class Calendar(SlotsMixin, Aggregate):
            most: ClassVar[int] = 3

        assert "most" in Calendar.__class_vars__
        assert "slots" not in Calendar.__class_vars__

    def test_two_elements_get_their_own_child_entity_field(self):
        class First(SlotsMixin, Aggregate):
            pass

        class Second(SlotsMixin, Aggregate):
            pass

        assert vars(First)["slots"] is not vars(Second)["slots"]

    def test_a_quoted_child_entity_resolves_at_init(self, test_domain):
        class Calendar(QuotedSlotsMixin, Aggregate):
            title: str = "t"

        class LateSlot(Entity, part_of=Calendar):
            name: str

        test_domain.register(Calendar)
        test_domain.register(LateSlot)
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

        film = register(Film)(rating="good", scores=["3"], past=["4"])

        assert Film().rating is None
        assert film.rating is Rating.GOOD
        assert film.scores == [3]
        assert film.past == [4]

    def test_a_name_that_never_resolves_raises_at_init(self, test_domain):
        class Film(MisspeltMixin, Aggregate):
            pass

        test_domain.register(Film)

        with pytest.raises(ConfigurationError, match="undefined `Raiting`"):
            test_domain.init(traverse=False)
