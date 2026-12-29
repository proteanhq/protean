"""A plain value over an inherited field replaces the field's default and keeps its rules."""

import warnings
from datetime import UTC, datetime, time
from enum import Enum
from typing import Any

import pytest
from pydantic import BaseModel, Field, PydanticUserError, field_validator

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
from protean._deprecation import RemovedInProtean021Warning
from protean.core.value_object import value_object_from_entity
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import (
    Identifier,
    List,
    Status,
    String,
    auto,
    field,
    timestamp,
)
from protean.fields import ValueObject as ValueObjectField
from tests.field import plain_defaults_declared_late as late
from tests.field.coupons import CouponCode, dump_coupon, make_coupon
from tests.ir.support import shared_types as shared

TIME_MESSAGE = (
    "A `time` field takes a time with no `tzinfo` or UTC offset. Pass a naive "
    "`time`, and keep the time zone in a field of its own"
)


class State(Enum):
    DRAFT = "draft"
    LIVE = "live"


class Shop(Aggregate):
    label: str = field(max_length=3)
    code = String(max_length=3)
    opens: time = field(default=time(9))


@pytest.fixture(params=["before", "after", "body"])
def position(request) -> str:
    return request.param


@pytest.fixture
def child(position):
    """Return a function that builds a subclass whose values come from the position under test."""

    def build(base: type, **values: Any) -> type:
        body = {"__module__": __name__}
        if position == "body":
            return type("Child", (base,), {**body, **values})
        mixin = type("Defaults", (), values)
        bases = (mixin, base) if position == "before" else (base, mixin)
        return type("Child", bases, body)

    return build


@pytest.fixture
def held(test_domain):
    def register(*classes: type, **options: Any) -> type:
        for cls in classes:
            test_domain.register(cls, **options)
        test_domain.init(traverse=False)
        return classes[0]

    return register


def messages(cls: type, **values: Any) -> dict[str, list[str]]:
    with pytest.raises(ValidationError) as exc:
        cls(**values)
    return exc.value.messages


def refuse_long_text(cls: type, value: str) -> str:
    if len(value) > 3:
        raise ValueError("too long")
    return value


class TestTheRulesOfTheBaseField:
    @pytest.mark.parametrize("name", ["label", "code"])
    def test_a_length_limit_holds(self, child, held, name):
        cls = child(Shop, **{"label": "x", name: "y"})
        held(cls, Shop)

        assert getattr(cls(), name) == "y"
        refused = messages(cls, **{name: "abcdef"})
        assert list(refused) == [name]
        assert refused == messages(Shop, **{"label": "a", name: "abcdef"})

    def test_an_assignment_after_construction_is_checked(self, child, held):
        shop = held(child(Shop, label="x"))()
        with pytest.raises(ValidationError) as exc:
            shop.label = "abcdef"
        assert list(exc.value.messages) == ["label"]
        assert shop.label == "x"

    def test_a_time_refuses_a_tzinfo(self, child, held):
        cls = held(child(Shop, label="x", opens=time(1)))

        assert cls().opens == time(1)
        assert messages(cls, opens=time(9, tzinfo=UTC)) == {"opens": [TIME_MESSAGE]}

    def test_a_filter_refuses_a_tzinfo_as_on_the_base(self, child, held, test_domain):
        cls = child(Shop, label="x", opens=time(1))
        held(cls, Shop)

        found = {}
        for element in (Shop, cls):
            repository = test_domain.repository_for(element)
            repository.add(element(label="a"))
            with pytest.raises(ValidationError) as exc:
                repository.query.filter(opens__gt=time(1, tzinfo=UTC)).all()
            found[element] = exc.value.messages
        assert found[cls] == found[Shop]
        assert TIME_MESSAGE in str(found[cls])

    def test_each_rule_runs_once(self, child, held):
        seen = []

        def record(value: str) -> None:
            seen.append(value)

        class Base(Aggregate):
            label: str = field(max_length=3, validators=[record])

        cls = held(child(Base, label="x"))
        seen.clear()
        cls(label="y")
        assert seen == ["y"]
        assert len(cls.model_fields["label"].metadata) == len(
            Base.model_fields["label"].metadata
        )

    def test_a_converted_field_converts(self, child, held):
        class Base(Aggregate):
            coupon: CouponCode = field(converter=make_coupon, serializer=dump_coupon)

        cls = held(child(Base, coupon=CouponCode("RUSH10")))
        assert cls().coupon == CouponCode("RUSH10")
        assert cls().to_dict()["coupon"] == "RUSH10"
        assert cls(coupon="SAVE10").coupon == CouponCode("SAVE10")

    def test_a_naive_datetime_is_read_as_utc(self, child, held):
        class Base(Aggregate):
            seen: datetime

        cls = held(child(Base, seen=datetime(2026, 1, 1)))
        assert cls().seen == datetime(2026, 1, 1, tzinfo=UTC)

    def test_frozen_and_init_false_hold(self, child, held):
        class Base(Aggregate):
            label: str = field(default="a", frozen=True)
            total: int = field(default=1, init=False)

        cls = held(child(Base, label="x", total=2))
        shop = cls()
        assert (shop.label, shop.total) == ("x", 2)
        with pytest.raises(ValidationError):
            shop.label = "y"
        with pytest.raises(TypeError, match="init=False"):
            cls(total=3)

    def test_the_description_and_a_unique_field_hold(self, child, held):
        class Base(Aggregate):
            label: str = field(
                unique=True, max_length=3, description="Shown on the door"
            )

        cls = held(child(Base, label="x"))
        info = cls.model_fields["label"]
        assert info.description == "Shown on the door"
        assert info.json_schema_extra == Base.model_fields["label"].json_schema_extra

    def test_an_optional_field_function_still_takes_none(self, child, held):
        cls = held(child(Shop, label="x", code="y"))
        assert cls(code=None).code is None


class TestAcceptedValues:
    def test_none_over_an_optional_field(self, child, held):
        class Base(Aggregate):
            label: str | None = field(default="a", max_length=3)

        cls = held(child(Base, label=None))
        assert cls().label is None
        assert list(messages(cls, label="abcdef")) == ["label"]

    @pytest.mark.parametrize("typed", [True, False])
    def test_an_enum_member_over_a_field_with_transitions(self, child, held, typed):
        transitions = {State.DRAFT: [State.LIVE]}

        class Annotated(Aggregate):
            state: State = field(default=State.LIVE, transitions=transitions)

        class Assigned(Aggregate):
            state = Status(State, default="live", transitions=transitions)

        base = Annotated if typed else Assigned
        shop = held(child(base, state=State.DRAFT))()
        draft, live = (
            (State.DRAFT, State.LIVE)
            if typed
            else (State.DRAFT.value, State.LIVE.value)
        )
        assert shop.state == draft
        shop.state = live
        with pytest.raises(ValidationError):
            shop.state = draft

    def test_a_value_over_a_default_factory(self, child, held):
        class Base(Aggregate):
            label: str = field(default_factory=lambda: "made")

        assert held(child(Base, label="x"))().label == "x"

    def test_an_ellipsis_makes_the_field_required(self, child, held):
        class Base(Aggregate):
            label: str = field(default="a", max_length=3)

        cls = held(child(Base, label=...))
        assert messages(cls) == {"label": ["is required"]}
        assert list(messages(cls, label="abcdef")) == ["label"]

    @pytest.mark.parametrize("kind", ["field function", "Identifier", "added id"])
    def test_an_identifier_that_takes_a_default_keeps_taking_one(
        self, child, held, kind
    ):
        class Declared(Aggregate):
            ref = String(identifier=True)

        class Typed(Aggregate):
            ref = Identifier(identifier=True)

        class Added(Aggregate):
            label: str = "a"

        base, name = {
            "field function": (Declared, "ref"),
            "Identifier": (Typed, "ref"),
            "added id": (Added, "id"),
        }[kind]
        assert getattr(held(child(base, **{name: "one"}))(), name) == "one"

    def test_a_mutable_value_on_a_mixin_is_copied_for_each_instance(self, held):
        class Base(Aggregate):
            tags: list[str] = field(default_factory=list)
            notes: dict[str, Any] = field(default_factory=dict)

        class Defaults:
            tags = ["a"]
            notes = {"a": [1]}

        class Child(Defaults, Base):
            pass

        first, second = held(Child)(), Child()
        first.tags.append("b")
        assert (second.tags, Defaults.tags) == (["a"], ["a"])
        assert second.notes == {"a": [1]}
        assert list(messages(Child, tags="a")) == ["tags"]

    def test_a_value_object_over_an_annotated_field(self, child, held):
        class Address(ValueObject):
            city: str

        class Base(Command):
            home: Address

        home = Address(city="Paris")
        cls = child(Base, home=home)
        assert cls.model_fields["home"].default == home


class TestRefusedValues:
    @pytest.mark.parametrize(
        "name, value",
        [
            ("label", "abcdef"),
            ("label", ""),
            ("label", None),
            ("code", "abcdef"),
            ("opens", time(1, tzinfo=UTC)),
            ("count", 1),
            ("even", 3),
        ],
    )
    def test_a_value_that_breaks_a_rule_raises_at_class_creation(
        self, child, name, value
    ):
        def check_even(number: int) -> None:
            if number % 2:
                raise ValueError("must be even")

        class Base(Shop):
            count: int = field(default=5, min_value=2)
            even: int = field(default=2, validators=[check_even])

        with pytest.raises(IncorrectUsageError) as exc:
            child(Base, **{name: value})
        assert f"Field `{name}` has the default" in str(exc.value)

    def test_an_empty_value_over_a_field_of_a_plain_mixin_names_the_subclass(
        self, child
    ):
        class Noted:
            note: str = "hi"

        class Base(Noted, Aggregate):
            pass

        with pytest.raises(IncorrectUsageError) as exc:
            child(Base, note="")
        assert "declare the field on `Child` with `min_length=0`" in str(exc.value)

    def test_a_mutable_value_in_the_class_body_raises(self):
        class Base(Aggregate):
            tags: list[str] = field(default_factory=list)

        with pytest.raises(IncorrectUsageError, match="mutable default"):
            type("Child", (Base,), {"__module__": __name__, "tags": ["a"]})

    def test_a_mutable_value_on_a_mixin_that_breaks_a_rule_raises(self):
        class Base(Aggregate):
            tags: list[str] = field(default_factory=list, max_length=1)

        with pytest.raises(IncorrectUsageError, match="which the field rejects"):
            type(
                "Child",
                (type("Defaults", (), {"tags": ["a", "b"]}), Base),
                {"__module__": __name__},
            )

    @pytest.mark.parametrize("role", ["create", "save"])
    @pytest.mark.parametrize(
        "value", [datetime(2026, 1, 1, tzinfo=UTC), "2026-01-01", None, ...]
    )
    def test_a_time_role_takes_no_default(self, child, role, value):
        class Base(Aggregate):
            at: datetime = timestamp(on=role)

        with pytest.raises(IncorrectUsageError) as exc:
            child(Base, at=value)
        assert str(exc.value) == (
            f"Field `at` of `Child` gets the plain value `{value!r}`, and `Base` "
            f"declares it with `timestamp()`. Protean fills the field from the "
            f"domain clock, so it takes no default. Remove the value, or annotate "
            f"`at` on `Child` to declare another field."
        )

    @pytest.mark.parametrize("declare", [field, auto])
    def test_an_identifier_takes_no_default(self, child, declare):
        class Base(Aggregate):
            ref: str = declare(identifier=True)

        with pytest.raises(IncorrectUsageError) as exc:
            child(Base, ref="one")
        assert "Field `Child.ref` is the identifier, and it has a `default`" in str(
            exc.value
        )

    def test_no_default_on_a_frozen_field_that_the_constructor_refuses(self, child):
        class Base(Aggregate):
            label: str = field(default="a", frozen=True, init=False)

        with pytest.raises(IncorrectUsageError, match="nothing can give it a value"):
            child(Base, label=...)

    @pytest.mark.parametrize(
        "mode, validate",
        [
            ("before", lambda cls, value: value),
            ("wrap", lambda cls, value, handler: handler(value)),
            ("plain", refuse_long_text),
        ],
    )
    def test_a_field_with_an_input_validator_refuses_the_default_at_construction(
        self, child, held, mode, validate
    ):
        with pytest.warns(RemovedInProtean021Warning):

            class Base(Aggregate):
                label: str = field(default="a", max_length=3)
                check = field_validator("label", mode=mode)(classmethod(validate))

        cls = held(child(Base, label="abcdef"), Base)
        assert list(messages(cls)) == ["label"]
        assert cls(label="b").label == "b"


class TestTheClassesAroundTheSubclass:
    def test_the_base_and_a_sibling_stay_unchanged(self, child, held):
        class Base(Aggregate):
            label: str = field(default="a", max_length=3)

        info = Base.model_fields["label"]
        spec = Base.__protean_field_meta__["label"]
        before = (info.default, list(info.metadata), spec.default)

        cls = child(Base, label="x")

        class Sibling(Base):
            pass

        held(cls, Base, Sibling)
        assert Base.model_fields["label"].default == before[0]
        assert Base.model_fields["label"].metadata == before[1]
        assert Base.__protean_field_meta__["label"] is spec
        assert spec.default == before[2]
        assert cls.__protean_field_meta__["label"].default == "x"
        assert (Base().label, Sibling().label, cls().label) == ("a", "a", "x")

    def test_a_grandchild_inherits_the_default_and_the_rules(self, child, held):
        cls = child(Shop, label="x")
        grandchild = type("Grandchild", (cls,), {"__module__": __name__})
        held(grandchild)
        assert grandchild().label == "x"
        assert list(messages(grandchild, label="abcdef")) == ["label"]

    def test_a_grandchild_replaces_the_default_again(self, child, held):
        grandchild = child(child(Shop, label="x"), label="y")
        assert held(grandchild)().label == "y"
        assert list(messages(grandchild, label="abcdef")) == ["label"]

    def test_a_grandchild_ignores_a_mixin_value_its_parent_replaced(self, held):
        class Defaults:
            label = "x"

        class Child(Defaults, Shop):
            label: str = field(default="abcde", max_length=5)

        class Grandchild(Child):
            pass

        assert held(Grandchild)().label == "abcde"
        assert list(messages(Grandchild, label="abcdef")) == ["label"]

    def test_a_mixin_after_the_base_replaces_the_default_of_an_earlier_mixin(
        self, held
    ):
        class Defaults:
            label = "x"

        class LaterDefaults:
            label = "y"

        class Child(Defaults, Shop):
            pass

        class Grandchild(Child, LaterDefaults):
            pass

        assert held(Grandchild)().label == "y"
        assert list(messages(Grandchild, label="abcdef")) == ["label"]

    def test_the_first_base_with_the_field_gives_its_rules(self, held):
        class Other(Aggregate):
            label: str = field(max_length=5)

        class Defaults:
            label = "x"

        class Child(Defaults, Other, Shop):
            pass

        assert held(Child)().label == "x"
        assert Child(label="abcde").label == "abcde"
        assert list(messages(Child, label="abcdef")) == ["label"]

    def test_the_published_field_gives_no_shadow_warning(self, child):
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            cls = child(Shop, label="x", opens=time(1))
        assert cls.model_fields["label"].default == "x"

    def test_an_annotated_field_over_a_mixin_value_still_warns(self):
        class Defaults:
            label = "x"

        with pytest.warns(UserWarning, match='"label" in .* shadows an attribute'):

            class Child(Defaults, Shop):
                label: str = "y"


class ShopEntity(Entity):
    label: str = field(max_length=3)


class ShopValue(ValueObject):
    label: str = field(max_length=3)


class ShopCommand(Command):
    label: str = field(max_length=3)


class ShopEvent(Event):
    label: str = field(max_length=3)


class ShopQuery(Query):
    label: str = field(max_length=3)


class ShopProjection(Projection):
    ref: str = field(identifier=True, max_length=20)
    label: str = field(max_length=3)


class ShopManager(ProcessManager):
    label: str = field(max_length=3)

    @handle(ShopEvent, start=True, correlate="label")
    def start(self, event: ShopEvent) -> None:
        self.label = event.label


class TestEachElementKind:
    @pytest.mark.parametrize(
        "base, options, values",
        [
            (Shop, {}, {}),
            (ShopEntity, {"part_of": Shop}, {}),
            (ShopValue, {}, {}),
            (ShopCommand, {"part_of": Shop}, {}),
            (ShopEvent, {"part_of": Shop}, {}),
            (ShopQuery, {"part_of": ShopProjection}, {}),
            (ShopProjection, {}, {"ref": "one"}),
            (
                ShopManager,
                {"stream_categories": ["test::shop"]},
                {},
            ),
        ],
    )
    def test_the_default_and_the_rules(self, test_domain, child, base, options, values):
        cls = child(base, label="x")
        test_domain.register(Shop)
        test_domain.register(ShopProjection)
        test_domain.register(ShopEvent, part_of=Shop)
        test_domain.register(cls, **options)
        test_domain.init(traverse=False)

        assert cls(**values).label == "x"
        assert list(messages(cls, **values, label="abcdef")) == ["label"]

    def test_a_parametrized_query(self, child):
        cls = child(ShopQuery, label="x")
        assert cls.model_fields["label"].default == "x"
        assert cls.model_fields["label"].metadata

    def test_a_class_registered_with_a_decorator(self, test_domain):
        class Defaults:
            label = "x"

        @test_domain.aggregate
        class Child(Defaults, Shop):
            opens = time(1)

        test_domain.init(traverse=False)
        assert (Child().label, Child().opens) == ("x", time(1))
        assert list(messages(Child, label="abcdef")) == ["label"]

    def test_a_fact_event_carries_the_field(self, child, held):
        cls = held(child(Shop, label="x"), fact_events=True)
        fact = cls._fact_event_cls(**{**cls().to_dict(), "_version": 0})
        assert fact.label == "x"

    def test_the_ir_reports_the_new_default(self, child):
        cls = child(Shop, label="x")
        ir = shared.build_ir(cls)
        (cluster,) = ir["clusters"].values()
        label = cluster["aggregate"]["fields"]["label"]
        assert (label["default"], label["max_length"]) == ("x", 3)


class TestACopyOfAnEntity:
    def test_the_error_text_of_the_source_field_holds(self, child):
        """``from_dict()`` reads the error text on the entity, because the copy holds none."""

        class Item(Entity):
            serial: str = auto(error_messages={"required": "Scan the item"})

        copied = child(value_object_from_entity(Item), serial=...)
        with pytest.raises(ValidationError) as exc:
            copied.from_dict({"id": "i-1"}, rebuild=True)
        assert exc.value.messages == {"serial": ["Scan the item"]}


class TestAnAnnotationThatResolvesAtInit:
    @pytest.mark.parametrize(
        "cls", [late.BeforeShop, late.AfterShop, late.BodyShop, late.BranchShop]
    )
    def test_the_default_and_the_rules(self, held, cls):
        held(cls)
        assert (cls().label, cls().opens) == ("x", time(1))
        assert list(messages(cls, label="abcdef")) == ["label"]
        assert messages(cls, opens=time(9, tzinfo=UTC)) == {"opens": [TIME_MESSAGE]}

    def test_a_mutable_value_on_a_mixin(self, held):
        held(late.BeforeShop)
        late.BeforeShop().tags.append("b")
        assert late.BeforeShop().tags == ["a"]

    def test_an_ellipsis_makes_the_field_required(self, held):
        held(late.RequiredShop)
        assert messages(late.RequiredShop) == {"label": ["is required"]}

    @pytest.mark.parametrize("cls", [late.LongLabel, late.LongMixinLabel])
    def test_a_value_that_breaks_a_rule_raises_at_init(self, held, cls):
        with pytest.raises(IncorrectUsageError, match="Field `label` has the default"):
            held(cls)

    def test_a_field_that_takes_no_default_raises_at_class_creation(self, child):
        with pytest.raises(IncorrectUsageError, match="fills the field from the"):
            child(late.LateStamped, at=datetime(2026, 1, 1))
        with pytest.raises(IncorrectUsageError, match="is the identifier"):
            child(late.LateIdentified, code="x")

    def test_a_subclass_of_a_resolved_base(self, held, child):
        held(late.LateShop)
        cls = held(child(late.LateShop, label="x", opens=time(1)))
        assert (cls().label, cls().opens) == ("x", time(1))
        assert messages(cls, opens=time(9, tzinfo=UTC)) == {"opens": [TIME_MESSAGE]}

    def test_a_name_local_to_the_function(self, held, child):
        Opening = time

        class Base(Aggregate):
            opens: "Opening"

        cls = held(child(Base, opens=time(1)))
        assert cls().opens == time(1)
        assert messages(cls, opens=time(9, tzinfo=UTC)) == {"opens": [TIME_MESSAGE]}

    def test_a_value_object_named_by_a_string(self, test_domain, child):
        class Address(ValueObject):
            city: str

        class Contact(ValueObject):
            home = ValueObjectField("Address")

        cls = child(Contact, home=Address(city="Paris"))
        test_domain.register(Address)
        test_domain.register(cls)
        test_domain.init(traverse=False)
        assert cls().home == Address(city="Paris")
        assert list(messages(cls, home=3)) == ["home"]


class TestWhatStaysTheSame:
    def test_a_mixin_that_annotates_the_name_replaces_the_field(self, held):
        class Defaults:
            label: str = "x"

        class Child(Defaults, Shop):
            pass

        assert held(Child)(label="abcdef").label == "abcdef"

    def test_a_property_on_a_mixin_is_no_default(self):
        class Defaults:
            @property
            def label(self) -> str:
                return "x"

        class Child(Defaults, Shop):
            pass

        assert "label" in Child.model_fields

    def test_a_constant_of_an_element_class_is_no_plain_value(self):
        class Constant(Aggregate):
            label = "abcdef"

        class Child(Constant, Shop):
            pass

        assert Child.model_fields["label"].default == "abcdef"

    def test_an_unknown_name_with_no_annotation_raises(self):
        with pytest.raises(PydanticUserError, match="closes"):
            type("Child", (Shop,), {"__module__": __name__, "closes": time(1)})

    def test_a_namespace_with_its_own_annotations_declares_the_field(self, held):
        class Defaults:
            label = "x"

        body = {"__annotations__": {"label": str}, "label": "abcdef"}
        with pytest.warns(UserWarning, match="shadows an attribute"):
            cls = type("Child", (Defaults, Shop), {"__module__": __name__, **body})
        assert held(cls)().label == "abcdef"

    def test_a_field_of_a_model_outside_protean_needs_an_annotation(self):
        class Outside(BaseModel):
            opens: time = time(9)

        class Base(Outside, Aggregate):
            pass

        with pytest.raises(PydanticUserError, match="opens"):
            type("Child", (Base,), {"__module__": __name__, "opens": time(1)})

    @pytest.mark.parametrize(
        "name, value, message",
        [
            ("label", "abcdef", "which the field rejects"),
            ("count", "two", "which the field rejects"),
            ("tags", ["a"], "has the mutable default"),
            ("count", int, "a function or class"),
        ],
    )
    def test_a_body_value_that_a_field_of_a_model_outside_protean_rejects(
        self, name, value, message
    ):
        class Outside(BaseModel):
            label: str = Field("a", max_length=3)
            count: int = 1
            tags: list[str] = Field(default_factory=list)

        class Base(Outside, Aggregate):
            pass

        with pytest.raises(IncorrectUsageError, match=f"Field `{name}` .*{message}"):
            type("Child", (Base,), {"__module__": __name__, name: value})

    def test_a_list_field_function_still_refuses_a_mutable_body_value(self):
        class Base(Aggregate):
            tags = List(content_type=str)

        with pytest.raises(IncorrectUsageError, match="mutable default"):
            type("Child", (Base,), {"__module__": __name__, "tags": ["a"]})
