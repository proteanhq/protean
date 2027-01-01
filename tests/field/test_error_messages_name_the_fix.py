"""Each refusal that ADR-0050 states names the form, argument or setting to use."""

import datetime
import enum
import json
import shutil
import uuid
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Annotated, Any, Literal, NamedTuple

import pydantic
import pytest

from protean import (
    Aggregate,
    Command,
    DatabaseModel,
    Entity,
    Event,
    ProcessManager,
    Projection,
    Query,
    ValueObject,
    apply,
    handle,
    invariant,
)
from protean.core.index import Index
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    InvalidOperationError,
    NotSupportedError,
    ValidationError,
)
from protean.fields import auto, computed, field, timestamp
from protean.scaffold import ModelParseError, parse_model
from tests.shared import provider_adapter
from tests.support.upgrade_roles import upgrade

ADR = (
    Path(__file__).resolve().parents[2]
    / "docs/adr/0050-annotation-states-the-type-field-states-the-rules.md"
)


class Case(NamedTuple):
    """One refusal, the ADR line that states it and the fix its message names."""

    id: str
    line: int
    quote: str
    trigger: Callable[[Any], object]
    raises: type[Exception]
    fix: str


CASES: list[Case] = []


class RemovedName(NamedTuple):
    """One removed name, the error its use raises and the fix for it.

    ADR-0050 keeps no stub for a removed name, so Python or Pydantic raises the
    error. ``protean upgrade --check`` names the fix, in its finding at the line
    of ``REMOVED_FORMS`` that starts with ``use``.
    """

    name: str
    line: int
    quote: str
    trigger: Callable[[Any], object]
    raises: type[Exception]
    use: str
    fix: str


REMOVED_FORMS = (
    Path(__file__).resolve().parents[1] / "support/upgrade_trees/removed_names/shop.py"
)
REMOVED: list[RemovedName] = []


def refusal(
    line: int, quote: str, raises: type[Exception], fix: str
) -> Callable[[Callable[[Any], object]], Callable[[Any], object]]:
    """Add the decorated function to ``CASES`` under its own name."""

    def add(trigger: Callable[[Any], object]) -> Callable[[Any], object]:
        name = trigger.__name__.replace("_", "-")
        CASES.append(Case(name, line, quote, trigger, raises, fix))
        return trigger

    return add


def _init(domain: Any, *elements: type) -> None:
    for element in elements:
        domain.register(element)
    domain.init(traverse=False)


def has_at_sign(value: str) -> None:
    """Raise when ``value`` holds no at sign."""
    if "@" not in value:
        raise ValueError("an email holds an @")


class Stage(enum.Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"


class OtherStage(enum.Enum):
    LOST = "LOST"


class MixedValues(enum.Enum):
    TEXT = "a"
    NUMBER = 1


class CouponCode:
    def __init__(self, value: str) -> None:
        self.value = value


def dump_coupon(coupon: CouponCode) -> str:
    """Return the text of ``coupon``."""
    return coupon.value


class Address(ValueObject):
    street: str
    city: str


class Customer(Aggregate):
    name: str = field(max_length=100)
    loyalty_points: int = 0
    notes: str | None = None
    shipping_address: Address | None = None


class Note(Aggregate):
    body: str
    nickname: str = "anon"


class OrderItem(Entity, part_of="Order"):
    sku: str = field(max_length=20)


class Shipment(Entity, part_of="Order"):
    carrier: str


class Order(Aggregate):
    items: list[OrderItem] = field(default_factory=list)
    shipment: Shipment | None = None
    shipping_address: Address | None = None
    past_addresses: list[Address] = field(default_factory=list)


def _order(domain: Any, **values: Any) -> Order:
    _init(domain, Order, OrderItem, Shipment, Address)
    return Order(**values)


# Decision 1


@refusal(75, "`name: str` never holds `None`", ValidationError, "valid string")
def none_in_a_field_without_none(domain):
    _init(domain, Customer, Address)
    Customer(name=None)


@refusal(85, "A child entity item may not", IncorrectUsageError, "`list[OrderItem]`")
def a_child_item_that_accepts_none(domain):
    class Cart(Aggregate):
        items: list[OrderItem | None] = field(default_factory=list)


@refusal(
    82, "a list also holds a child entity", IncorrectUsageError, "`list[OrderItem]`"
)
def a_set_of_child_entities(domain):
    class Cart(Aggregate):
        items: set[OrderItem] = field(default_factory=set)


@refusal(83, "dict's key is `str`", IncorrectUsageError, "`dict[str, ")
def a_dict_key_that_is_not_text(domain):
    class Cart(Aggregate):
        counts: dict[int, str]


@refusal(87, "`list[list[int]]`", IncorrectUsageError, "Declare a value object")
def a_collection_inside_a_collection(domain):
    class Grid(Aggregate):
        rows: list[list[int]]


class Payload(Aggregate):
    data: dict[str, Any] = field(default_factory=dict)


@refusal(93, '`{"placed": datetime.now()}` raises', ValidationError, "JSON type")
def content_that_is_not_json_at_construction(domain):
    _init(domain, Payload)
    Payload(data={"placed": datetime.datetime.now()})


@refusal(92, "when the field is assigned", ValidationError, "JSON type")
def content_that_is_not_json_on_assignment(domain):
    _init(domain, Payload)
    payload = Payload()
    payload.data = {"placed": datetime.datetime.now()}


@refusal(95, "a bare `dict`", IncorrectUsageError, "`dict[str, Any]`")
def a_bare_dict(domain):
    class Cart(Aggregate):
        value: dict


@refusal(95, "`list` or `Any`", IncorrectUsageError, "`list[Any]`")
def a_bare_list(domain):
    class Cart(Aggregate):
        value: list


@refusal(95, "`list` or `Any`", IncorrectUsageError, "`dict[str, Any] | list[Any]`")
def a_bare_any(domain):
    class Cart(Aggregate):
        value: Any


@refusal(95, "a `frozenset`", IncorrectUsageError, "`set[T]`")
def a_frozenset(domain):
    class Cart(Aggregate):
        value: frozenset[str]


@refusal(96, "tuple", IncorrectUsageError, "`list[T]`")
def a_tuple(domain):
    class Cart(Aggregate):
        value: tuple[int, int]


@refusal(96, "a union of two types", IncorrectUsageError, "Write one type")
def a_union_of_two_types(domain):
    class Cart(Aggregate):
        value: int | str


@refusal(96, "a `Literal`", IncorrectUsageError, "field(choices=[")
def a_literal(domain):
    class Cart(Aggregate):
        value: Literal["S", "M"]


@refusal(96, "a Pydantic type", IncorrectUsageError, "Write `str`")
def a_pydantic_type(domain):
    class Cart(Aggregate):
        value: pydantic.EmailStr


@refusal(
    97,
    "with no `converter` and `serializer`",
    IncorrectUsageError,
    "field(converter=..., serializer=...)",
)
def a_plain_class(domain):
    class Cart(Aggregate):
        value: CouponCode


@refusal(
    103,
    "not all `str` or all `int` raises",
    IncorrectUsageError,
    "all `str` or all `int`",
)
def an_enum_of_mixed_values(domain):
    class Cart(Aggregate):
        value: MixedValues


@refusal(106, "a bad string raises", ValidationError, "valid UUID")
def a_bad_uuid_string(domain):
    class Cart(Aggregate):
        token: uuid.UUID

    _init(domain, Cart)
    Cart(token="nope")


@refusal(108, "an aware `time` raises", ValidationError, "field of its own")
def an_aware_time(domain):
    class Shop(Aggregate):
        opens_at: datetime.time

    _init(domain, Shop)
    Shop(opens_at=datetime.time(9, tzinfo=datetime.UTC))


# Decision 2


@refusal(129, "# required:", ValidationError, "is required")
def a_required_field_left_out(domain):
    _init(domain, Note)
    Note()


@refusal(
    139,
    'refuses `""`, with a default or without one',
    ValidationError,
    "set `min_length=0` on the field",
)
def an_empty_text_without_a_default(domain):
    _init(domain, Note)
    Note(body="")


@refusal(
    139,
    'refuses `""`, with a default or without one',
    ValidationError,
    "set `min_length=0` on the field",
)
def an_empty_text_with_a_default(domain):
    _init(domain, Note)
    Note(body="text", nickname="")


@refusal(
    141,
    'of `""` with no `min_length=0` raises at class creation',
    IncorrectUsageError,
    "min_length=0",
)
def a_default_of_empty_text(domain):
    class Draft(Aggregate):
        caption: str = ""


@refusal(
    142,
    '`list[str]` or a `set[str]` refuses `""`',
    ValidationError,
    "set `min_length=0` in a shared type",
)
def an_empty_text_in_a_list(domain):
    class Post(Aggregate):
        tags: list[str]

    _init(domain, Post)
    Post(tags=["a", ""])


@refusal(
    142,
    '`list[str]` or a `set[str]` refuses `""`',
    ValidationError,
    "set `min_length=0` in a shared type",
)
def an_empty_text_in_a_set(domain):
    class Post(Aggregate):
        tags: set[str]

    _init(domain, Post)
    Post(tags={""})


@refusal(
    144,
    "with no default refuses an empty value",
    ValidationError,
    "set `min_length=0` on the field",
)
def an_empty_required_list(domain):
    class Post(Aggregate):
        tags: list[str]

    _init(domain, Post)
    Post(tags=[])


@refusal(
    144,
    "with no default refuses an empty value",
    ValidationError,
    "set `min_length=0` on the field",
)
def an_empty_required_set(domain):
    class Post(Aggregate):
        tags: set[str]

    _init(domain, Post)
    Post(tags=set())


@refusal(
    144,
    "with no default refuses an empty value",
    ValidationError,
    "set `min_length=0` on the field",
)
def an_empty_required_dict(domain):
    class Post(Aggregate):
        counts: dict[str, int]

    _init(domain, Post)
    Post(counts={})


@refusal(
    148,
    "A `str` that is indexed",
    IncorrectUsageError,
    "Declare the field with `field(max_length=...)`",
)
def an_indexed_text_without_a_length(domain):
    class Member(Aggregate, indexes=[Index("email")]):
        email: str

    _init(domain, Member)


@refusal(
    148,
    "indexed, unique or a",
    IncorrectUsageError,
    "Add `max_length` to the declaration",
)
def a_unique_text_without_a_length(domain):
    class Member(Aggregate):
        email: str = field(unique=True)

    _init(domain, Member)


@refusal(
    150,
    "the identifier of an aggregate",
    IncorrectUsageError,
    "Add `max_length` to the declaration",
)
def an_aggregate_identifier_without_a_length(domain):
    class Book(Aggregate):
        isbn: str = field(identifier=True)

    _init(domain, Book)


@refusal(
    150,
    "an aggregate, an entity",
    IncorrectUsageError,
    "Add `max_length` to the declaration",
)
def an_entity_identifier_without_a_length(domain):
    class Page(Entity, part_of=Order):
        code: str = field(identifier=True)

    _init(domain, Order, Page, OrderItem, Shipment, Address)


@refusal(
    151,
    "database-backed projection",
    IncorrectUsageError,
    "Add `max_length` to the declaration",
)
def a_projection_identifier_without_a_length(domain):
    class BookView(Projection):
        isbn: str = field(identifier=True)

    _init(domain, BookView)


# Decision 3


@refusal(171, "`= []`", IncorrectUsageError, "field(default_factory=list)")
def a_list_default(domain):
    class Cart(Aggregate):
        tags: list[str] = []


@refusal(171, "`= {}`", IncorrectUsageError, "field(default_factory=dict)")
def a_dict_default(domain):
    class Cart(Aggregate):
        counts: dict[str, int] = {}


@refusal(171, "`= set()`", IncorrectUsageError, "field(default_factory=set)")
def a_set_default(domain):
    class Cart(Aggregate):
        tags: set[str] = set()


@refusal(171, "`field(default=[])`", IncorrectUsageError, "field(default_factory=list)")
def a_list_passed_as_default(domain):
    class Cart(Aggregate):
        tags: list[str] = field(default=[])


@refusal(177, "A field with both raises", IncorrectUsageError, "`default_factory` for")
def a_default_and_a_factory(domain):
    class Cart(Aggregate):
        size: int = field(default=1, default_factory=int)


def _next_number(start: int) -> int:
    return start + 1


@refusal(
    178, "that takes an argument", IncorrectUsageError, "a function of no arguments"
)
def a_factory_that_takes_an_argument(domain):
    class Cart(Aggregate):
        size: int = field(default_factory=_next_number)


@refusal(180, '`quantity: int = "one"` raises', IncorrectUsageError, "valid integer")
def a_default_of_another_type(domain):
    class Cart(Aggregate):
        quantity: int = "one"


@refusal(
    180,
    "a function passed as `default`",
    IncorrectUsageError,
    "field(default_factory=today)",
)
def a_function_passed_as_default(domain):
    class Cart(Aggregate):
        placed_on: datetime.date = field(default=datetime.date.today)


@refusal(182, "raises `ValidationError`", ValidationError, "valid integer")
def a_factory_value_of_another_type(domain):
    class Cart(Aggregate):
        quantity: int = field(default_factory=lambda: "one")

    _init(domain, Cart)
    Cart()


@refusal(
    183,
    "keeps a field out of the constructor",
    TypeError,
    "assign it in a method of the class",
)
def a_passed_field_with_init_false(domain):
    class Cart(Aggregate):
        stage: Stage = field(default=Stage.DRAFT, init=False)

    _init(domain, Cart)
    Cart(stage=Stage.PLACED)


@refusal(
    185,
    "no factory and no `| None` raises at class creation",
    IncorrectUsageError,
    "Add a `default`, a `default_factory` or `| None`",
)
def init_false_with_no_source_of_a_value(domain):
    class Cart(Aggregate):
        stage: Stage = field(init=False)


@refusal(
    189,
    "A positional dict of values raises `TypeError`",
    TypeError,
    "Customer(**(template | {",
)
def a_positional_dict(domain):
    _init(domain, Customer, Address)
    Customer({"name": "Ann"})


# Decision 4


@refusal(
    236, "`min_value` on a `str`", IncorrectUsageError, "`int`, `float`, `Decimal`"
)
def a_bound_on_text(domain):
    class Cart(Aggregate):
        code: str = field(min_value=1)


@refusal(
    236, "a `str` choice on an `int`", IncorrectUsageError, "the field's type, `int`"
)
def a_text_choice_on_an_integer(domain):
    class Cart(Aggregate):
        size: int = field(choices=["S"])


@refusal(
    238,
    "is not a member of the field's Enum raises at class creation",
    IncorrectUsageError,
    "members of `Stage`",
)
def a_state_outside_the_enum(domain):
    class Cart(Aggregate):
        stage: Stage = field(
            default=Stage.DRAFT, transitions={Stage.DRAFT: [OtherStage.LOST]}
        )


def _transitions_on(base: type, domain: Any) -> None:
    class Record(base):
        stage: Stage = field(transitions={Stage.DRAFT: [Stage.PLACED]})


CASES += [
    Case(
        f"transitions-on-{name}",
        line,
        quote,
        partial(_transitions_on, base),
        IncorrectUsageError,
        "Remove `transitions`",
    )
    for name, base, line, quote in [
        ("a-value-object", ValueObject, 241, "a value object"),
        ("a-command", Command, 241, "a command"),
        ("an-event", Event, 241, "an event"),
        ("a-query", Query, 241, "and a query"),
    ]
]


@refusal(245, "Pydantic's `max_digits`", TypeError, "`precision`")
def max_digits(domain):
    field(max_digits=10)


@refusal(246, "`decimal_places` raise `TypeError`", TypeError, "`scale`")
def decimal_places(domain):
    field(decimal_places=2)


@refusal(254, "refuses assignment after construction", ValidationError, "channel")
def assignment_to_a_frozen_field(domain):
    class Cart(Aggregate):
        channel: str = field(frozen=True)

    _init(domain, Cart)
    cart = Cart(channel="web")
    cart.channel = "phone"


def _frozen_on(base: type, domain: Any) -> None:
    class Record(base):
        channel: str = field(frozen=True)


CASES += [
    Case(
        f"frozen-on-{name}",
        line,
        quote,
        partial(_frozen_on, base),
        IncorrectUsageError,
        "Remove `frozen",
    )
    for name, base, line, quote in [
        ("a-value-object", ValueObject, 257, "on a value object"),
        ("a-command", Command, 258, "command"),
        ("an-event", Event, 258, "an event"),
        ("a-query", Query, 258, "a query"),
    ]
]


@refusal(
    258, "with `init=False` and no default", IncorrectUsageError, "Add a `default`"
)
def frozen_with_init_false_and_no_default(domain):
    class Cart(Aggregate):
        channel: str | None = field(frozen=True, init=False)


@refusal(
    267,
    "raises at class creation",
    IncorrectUsageError,
    "A key is an argument that declares a check on the field",
)
def an_error_message_for_a_missing_check(domain):
    class Cart(Aggregate):
        code: str = field(error_messages={"max_length": "Too long"})


@refusal(247, "must match the whole value", ValidationError, "'[A-Z]{3}'")
def text_that_matches_only_in_part(domain):
    class Cart(Aggregate):
        code: str = field(pattern="[A-Z]{3}")

    _init(domain, Cart)
    Cart(code="ABCD")


@refusal(248, "on a list or a set", ValidationError, "at most 1 item")
def a_list_over_its_max_length(domain):
    class Cart(Aggregate):
        tags: list[str] = field(max_length=1)

    _init(domain, Cart)
    Cart(tags=["a", "b"])


@refusal(248, "on a list or a set", ValidationError, "at least 2 items")
def a_set_under_its_min_length(domain):
    class Cart(Aggregate):
        tags: set[str] = field(min_length=2)

    _init(domain, Cart)
    Cart(tags={"a"})


@refusal(249, "limit the number of keys", ValidationError, "at most 1 item")
def a_dict_over_its_max_length(domain):
    class Cart(Aggregate):
        counts: dict[str, int] = field(max_length=1)

    _init(domain, Cart)
    Cart(counts={"a": 1, "b": 2})


@refusal(263, "raise `ValueError`", ValidationError, "an email holds an @")
def a_value_a_validator_refuses(domain):
    class Cart(Aggregate):
        email: str = field(validators=[has_at_sign])

    _init(domain, Cart)
    Cart(email="ann")


def _storage_hint(keyword: str, domain: Any) -> None:
    field(**{keyword: "TEXT"})


CASES += [
    Case(
        keyword.replace("_", "-"),
        271,
        "Storage hints are not `field()` arguments",
        partial(_storage_hint, keyword),
        TypeError,
        "Declare the column on a `DatabaseModel` class",
    )
    for keyword in ("column_type", "column_name")
]


# Decision 5


def _shared_type_with(options: dict[str, Any], domain: Any) -> None:
    type Shared = Annotated[str, field(**options)]

    class Cart(Aggregate):
        code: Shared


CASES += [
    Case(
        f"{name}-inside-a-shared-type",
        line,
        quote,
        partial(_shared_type_with, options),
        IncorrectUsageError,
        fix,
    )
    for name, line, quote, options, fix in [
        ("identifier", 287, "`identifier`", {"identifier": True}, "in the field's own"),
        ("unique", 288, "`unique`", {"unique": True}, "in the field's own"),
        ("frozen", 289, "`frozen`", {"frozen": True}, "in the field's own"),
        ("init", 289, "`init`", {"init": False}, "in the field's own"),
        (
            "renamed-from",
            290,
            "`renamed_from`",
            {"renamed_from": "x"},
            "in the field's own",
        ),
        (
            "deprecated",
            290,
            "`deprecated`",
            {"deprecated": "1.0"},
            "in the field's own",
        ),
        ("default", 292, "A default", {"default": "a"}, "in the field's own"),
        ("a-factory", 292, "a factory", {"default_factory": str}, "in the field's own"),
        ("via", 293, "an association option", {"via": "x"}, "in the field's own"),
    ]
]


@refusal(288, "`transitions`", IncorrectUsageError, "in the field's own")
def transitions_inside_a_shared_type(domain):
    type Shared = Annotated[Stage, field(transitions={Stage.DRAFT: [Stage.PLACED]})]

    class Cart(Aggregate):
        stage: Shared


@refusal(288, "a time role", IncorrectUsageError, "in the field's own")
def a_time_role_inside_a_shared_type(domain):
    type Shared = Annotated[datetime.datetime, timestamp(on="create")]

    class Cart(Aggregate):
        placed_at: Shared


@refusal(295, "holding a `field()` on a field", IncorrectUsageError, "= field(...)")
def annotated_on_a_field(domain):
    class Cart(Aggregate):
        code: Annotated[str, field(max_length=8)]


@refusal(295, "inside `list[...]`", IncorrectUsageError, "a `type` statement")
def annotated_inside_a_list(domain):
    class Cart(Aggregate):
        codes: list[Annotated[str, field(max_length=8)]]


PlainCode = Annotated[str, field(max_length=8)]


@refusal(296, "plain assignment alias", IncorrectUsageError, "a `type` statement")
def annotated_in_a_plain_alias(domain):
    class Cart(Aggregate):
        code: PlainCode


type Email = Annotated[str, field(max_length=254, validators=[has_at_sign])]


@refusal(299, "in both raises", IncorrectUsageError, "Set `max_length` in one place")
def one_option_in_the_shared_type_and_the_field(domain):
    class Staff(Aggregate):
        work_email: Email = field(max_length=100)


# Decision 6


@refusal(
    335,
    "`T | None` on an identifier raises",
    IncorrectUsageError,
    "Annotate it as `str`",
)
def an_identifier_that_accepts_none(domain):
    class Book(Aggregate):
        isbn: str | None = field(identifier=True, max_length=13)


@refusal(339, "apart from `default`", TypeError, "`field(default_factory=...)`")
def auto_with_a_default(domain):
    auto(default="a")


@refusal(340, "`default_factory`", TypeError, "`field(default_factory=...)`")
def auto_with_a_factory(domain):
    auto(default_factory=str)


@refusal(
    340,
    "`identity_strategy`",
    TypeError,
    "Set `identity_strategy` in the domain's config",
)
def auto_with_an_identity_strategy(domain):
    auto(identifier=True, identity_strategy="uuid")


@refusal(341, "`identity_function`", TypeError, "default_factory=...")
def auto_with_an_identity_function(domain):
    auto(identifier=True, identity_function=str)


@refusal(
    341, "`identity_type`", TypeError, "Set `identity_type` in the domain's config"
)
def auto_with_an_identity_type(domain):
    auto(identifier=True, identity_type="integer")


@refusal(
    341,
    "An `auto` field with no annotation",
    IncorrectUsageError,
    "`code: str = auto()`",
)
def auto_with_no_annotation(domain):
    class Cart(Aggregate):
        code = auto(identifier=True)


@refusal(
    341, "or with `| None`", IncorrectUsageError, "Declare it as `code: str = auto()`"
)
def auto_that_accepts_none(domain):
    class Cart(Aggregate):
        code: str | None = auto()


@refusal(
    347,
    "raises at class creation on a value object",
    IncorrectUsageError,
    "Use `field(default_factory=...)`",
)
def auto_on_a_value_object(domain):
    class Money(ValueObject):
        code: str = auto()


@refusal(
    353,
    "Any other annotation raises at class creation",
    IncorrectUsageError,
    "`str`, `int` or `uuid.UUID`",
)
def an_identifier_of_another_type(domain):
    class Book(Aggregate):
        weight: float = field(identifier=True)


@refusal(
    357,
    "raises a `ConfigurationError` that names the",
    ConfigurationError,
    "Use `str` for this field",
)
def an_auto_annotation_the_domain_does_not_make(domain):
    class Cart(Aggregate):
        number: int = auto(identifier=True)

    domain.config["identity_type"] = "string"
    _init(domain, Cart)


@refusal(
    361,
    "a constant `default` on an identifier",
    IncorrectUsageError,
    "as `default_factory`",
)
def a_constant_default_on_an_identifier(domain):
    class Book(Aggregate):
        isbn: str = field(identifier=True, max_length=13, default="978")


@refusal(
    362,
    "with no identifier role on an aggregate",
    IncorrectUsageError,
    "Mark `id` with `identifier=True`",
)
def an_id_with_no_role_on_an_aggregate(domain):
    class Book(Aggregate):
        id: str


@refusal(362, "an entity or a", IncorrectUsageError, "Mark `id` with `identifier=True`")
def an_id_with_no_role_on_an_entity(domain):
    class Page(Entity, part_of="Book"):
        id: str


@refusal(363, "projection", IncorrectUsageError, "Mark `id` with `identifier=True`")
def an_id_with_no_role_on_a_projection(domain):
    class BookView(Projection):
        isbn: str = field(identifier=True, max_length=13)
        id: str


@refusal(
    365,
    "names `field(default_factory=..., unique=True)`",
    TypeError,
    "field(default_factory=..., unique=True)",
)
def the_removed_increment(domain):
    auto(increment=True)


# Decision 7


@refusal(387, "`default` and", TypeError, "Remove `default`")
def timestamp_with_a_default(domain):
    timestamp(on="create", default=None)


@refusal(387, "`default_factory`, which raise", TypeError, "Remove `default_factory`")
def timestamp_with_a_factory(domain):
    timestamp(on="create", default_factory=datetime.datetime.now)


@refusal(
    387,
    "`datetime | None` with either role",
    IncorrectUsageError,
    "Annotate it as `datetime.datetime`",
)
def a_create_time_that_accepts_none(domain):
    class Cart(Aggregate):
        placed_at: datetime.datetime | None = timestamp(on="create")


@refusal(
    387,
    "`datetime | None` with either role",
    IncorrectUsageError,
    "Annotate it as `datetime.datetime`",
)
def a_save_time_that_accepts_none(domain):
    class Cart(Aggregate):
        saved_at: datetime.datetime | None = timestamp(on="save")


@refusal(
    392,
    "the message names a `field(default_factory=...)`",
    IncorrectUsageError,
    "field(default_factory=...)",
)
def a_create_time_on_a_date(domain):
    class Cart(Aggregate):
        placed_on: datetime.date = timestamp(on="create")


@refusal(
    394,
    "it names a `datetime` field",
    IncorrectUsageError,
    "Declare a `datetime` field",
)
def a_save_time_on_a_date(domain):
    class Cart(Aggregate):
        saved_on: datetime.date = timestamp(on="save")


@refusal(
    399,
    '`timestamp(on="save", frozen=True)` raises',
    IncorrectUsageError,
    "remove `frozen`",
)
def a_frozen_save_time(domain):
    timestamp(on="save", frozen=True)


class AccountOpened(Event, part_of="Account"):
    account_id: str = field(identifier=True)


class Account(Aggregate, event_sourced=True):
    account_id: str = auto(identifier=True)
    opened_at: datetime.datetime = timestamp(on="create")
    owner: str

    @apply
    def opened(self, event: AccountOpened):
        self.account_id = event.account_id


NOW = datetime.datetime.now(datetime.UTC)


@refusal(
    407,
    "A time value passed to the constructor",
    TypeError,
    "Assign it inside an `@apply` method",
)
def a_time_passed_to_an_event_sourced_constructor(domain):
    _init(domain, Account, AccountOpened)
    Account(owner="Ann", opened_at=NOW)


@refusal(
    408,
    "assigned outside an `@apply` method",
    IncorrectUsageError,
    "change the field in the event's `@apply` method",
)
def a_time_assigned_outside_apply(domain):
    _init(domain, Account, AccountOpened)
    Account(owner="Ann").opened_at = NOW


@refusal(
    409,
    "a time field holds no value, and reading",
    IncorrectUsageError,
    "An `@apply` method sets the time fields",
)
def a_time_read_before_the_first_event(domain):
    _init(domain, Account, AccountOpened)
    _ = Account(owner="Ann").opened_at


def _save_time_on(base: type, domain: Any) -> None:
    class Record(base):
        saved_at: datetime.datetime = timestamp(on="save")


CASES += [
    Case(
        f"a-save-time-on-{name}",
        412,
        quote,
        partial(_save_time_on, base),
        IncorrectUsageError,
        'on="create"',
    )
    for name, base, quote in [
        ("a-value-object", ValueObject, "a value object"),
        ("a-command", Command, "a command"),
        ("an-event", Event, "an event"),
        ("a-query", Query, "a query"),
    ]
]


# Decision 8


@refusal(
    442,
    "`list[OrderItem] | None` raises",
    IncorrectUsageError,
    "field(default_factory=list)",
)
def a_child_list_that_accepts_none(domain):
    class Cart(Aggregate):
        items: list[OrderItem] | None = None


@refusal(
    444,
    "An aggregate named in an annotation raises",
    IncorrectUsageError,
    "Declare a field that holds the identifier of `Customer`",
)
def an_aggregate_in_an_annotation(domain):
    class Cart(Aggregate):
        customer: Customer


def _holds(base: type, element: type, domain: Any) -> None:
    class Record(base):
        value: element


CASES += [
    Case(
        f"{held}-in-{name}",
        line,
        quote,
        partial(_holds, base, element),
        IncorrectUsageError,
        "Declare a value object with the fields `Record.value` needs",
    )
    for held, element in [("an-entity", OrderItem), ("an-aggregate", Customer)]
    for name, base, line, quote in [
        ("a-command", Command, 445, "a command"),
        ("an-event", Event, 445, "an event"),
        ("a-value-object", ValueObject, 445, "a value object"),
        ("a-projection", Projection, 445, "a projection"),
        ("a-query", Query, 445, "a query"),
    ]
]


@refusal(
    449,
    "resolves to no registered class raises",
    ConfigurationError,
    "Register the class",
)
def a_quoted_name_of_no_registered_class(domain):
    class Cart(Aggregate):
        items: list["Missing"] = field(default_factory=list)  # noqa: F821

    _init(domain, Cart)


@refusal(
    456,
    "raises at class creation, naming `via`",
    IncorrectUsageError,
    "name another link with `via`",
)
def a_child_field_with_the_name_of_the_link(domain):
    class Line(Entity, part_of="Cart"):
        cart_id: str

    class Cart(Aggregate):
        lines: list[Line] = field(default_factory=list)

    _init(domain, Cart, Line)


@refusal(470, "`insert`", NotSupportedError, "Add the child with `append`")
def insert_into_a_child_list(domain):
    _order(domain).items.insert(0, OrderItem(sku="A-1"))


@refusal(470, "`sort`", NotSupportedError, "sorted(order.items, key=...)")
def sort_a_child_list(domain):
    _order(domain).items.sort()


@refusal(470, "`reverse`", NotSupportedError, "sorted(order.items, key=...)")
def reverse_a_child_list(domain):
    _order(domain).items.reverse()


@refusal(470, "`items[i] = x`", NotSupportedError, "Add the child with `append`")
def set_an_item_of_a_child_list(domain):
    order = _order(domain)
    order.items.append(OrderItem(sku="A-1"))
    order.items[0] = OrderItem(sku="A-2")


class Parcel(Entity, part_of="Van"):
    weight: int


class Van(Aggregate):
    parcels: list[Parcel] = field(default_factory=list)

    @invariant.post
    def the_van_holds_one_parcel(self) -> None:
        if len(self.parcels) > 1:
            raise ValidationError({"parcels": ["Send the other parcels in a new van"]})


@refusal(475, "undoes itself when one fails", ValidationError, "in a new van")
def a_child_that_breaks_an_invariant(domain):
    _init(domain, Van, Parcel)
    van = Van(parcels=[Parcel(weight=1)])
    try:
        van.parcels.append(Parcel(weight=2))
    finally:
        assert [parcel.weight for parcel in van.parcels] == [1]


@refusal(
    478, "child's identity raises", IncorrectUsageError, "Change that child in place"
)
def a_new_child_with_the_identity_of_a_stored_one(domain):
    order = _order(domain)
    order.items.append(OrderItem(id="1", sku="A-1"))
    order.items.append(OrderItem(id="1", sku="A-2"))


@refusal(
    483,
    "flattened keyword and attribute",
    ValidationError,
    "shipping_address=Address(...)",
)
def a_flattened_keyword(domain):
    _order(domain, shipping_address_city="Pune")


def _read_attribute(name: str, domain: Any) -> None:
    getattr(_order(domain), name)


REMOVED += [
    RemovedName(
        name, line, quote, partial(_read_attribute, name), AttributeError, use, fix
    )
    for name, line, quote, use, fix in [
        ("add_items", 473, "`add_`", "order.add_items", "order.items.append("),
        ("remove_items", 473, "`remove_`", "order.remove_items", "order.items.remove("),
        (
            "get_one_from_items",
            473,
            "`get_one_from_`",
            "order.get_one_from_items",
            "next((c for c in order.items if ...), None)",
        ),
        (
            "filter_items",
            473,
            "`filter_`",
            "order.filter_items",
            "[c for c in order.items if",
        ),
        (
            "shipping_address_city",
            483,
            "flattened keyword and attribute",
            "return order.shipping_address_city",
            "order.shipping_address.city",
        ),
    ]
]


DICT_TARGETS: list[tuple[str, int, str, str, object, str]] = [
    (
        "a-value-object",
        484,
        "A dict passed where a value object",
        "shipping_address",
        {"city": "Pune"},
        "Address.from_dict",
    ),
    (
        "a-child-entity",
        484,
        "a child entity",
        "shipment",
        {"carrier": "X"},
        "Shipment.from_dict",
    ),
    (
        "a-list-of-value-objects",
        484,
        "a list of either",
        "past_addresses",
        [{"city": "Pune"}],
        "Address.from_dict",
    ),
    (
        "a-list-of-child-entities",
        484,
        "a list of either",
        "items",
        [{"sku": "A-1"}],
        "OrderItem.from_dict",
    ),
]


def _construct_with(name: str, value: object, domain: Any) -> None:
    _order(domain, **{name: value})


def _assign(name: str, value: object, domain: Any) -> None:
    setattr(_order(domain), name, value)


CASES += [
    Case(
        f"a-dict-for-{target}-{where}",
        line,
        quote,
        partial(trigger, name, value),
        ValidationError,
        fix,
    )
    for where, trigger in [
        ("at-construction", _construct_with),
        ("on-assignment", _assign),
    ]
    for target, line, quote, name, value, fix in DICT_TARGETS
]


def _holder_of_an_address(base: type, options: dict[str, Any], domain: Any) -> type:
    class Holder(base, **options):
        code: str = field(identifier=True, max_length=8)
        address: Address

    _init(domain, Order, OrderItem, Shipment, Address, Holder)
    return Holder


class Parked(ValueObject):
    address: Address


class AddressSeen(Event, part_of="Order"):
    code: str = field(identifier=True)


class Delivery(ProcessManager, stream_categories=["test::order"]):
    address: Address | None = None

    @handle(AddressSeen, start=True, correlate="code")
    def on_seen(self, event: AddressSeen) -> None:
        pass


def _construct_holder(base: type, options: dict[str, Any], domain: Any) -> None:
    holder = _holder_of_an_address(base, options, domain)
    holder(code="a", address={"city": "Pune"})


def _assign_to_holder(base: type, options: dict[str, Any], domain: Any) -> None:
    holder = _holder_of_an_address(base, options, domain)
    built = holder(code="a", address=Address(street="1 Main St", city="Pune"))
    built.address = {"city": "Pune"}


# A value object, a command, an event and a query take no assignment.
CASES += [
    Case(
        f"a-dict-in-{name}-{where}",
        485,
        "on every element kind",
        partial(trigger, base, options),
        ValidationError,
        "Address.from_dict",
    )
    for where, trigger, kinds in [
        (
            "at-construction",
            _construct_holder,
            [
                ("an-entity", Entity, {"part_of": "Order"}),
                ("a-command", Command, {"part_of": "Order"}),
                ("an-event", Event, {"part_of": "Order"}),
                ("a-projection", Projection, {}),
            ],
        ),
        (
            "on-assignment",
            _assign_to_holder,
            [
                ("an-entity", Entity, {"part_of": "Order"}),
                ("a-projection", Projection, {}),
            ],
        ),
    ]
    for name, base, options in kinds
]


@refusal(485, "on every element kind", ValidationError, "Address.from_dict")
def a_dict_in_a_value_object(domain):
    _init(domain, Address, Parked)
    Parked(address={"city": "Pune"})


@refusal(485, "on every element kind", ValidationError, "Address.from_dict")
def a_dict_in_a_query(domain):
    class AddressView(Projection):
        code: str = field(identifier=True, max_length=8)

    class FindAddress(Query, part_of=AddressView):
        address: Address

    _init(domain, Address, AddressView, FindAddress)
    FindAddress(address={"city": "Pune"})


def _delivery(domain: Any, **values: Any) -> Delivery:
    _init(domain, Order, OrderItem, Shipment, Address, AddressSeen, Delivery)
    return Delivery(**values)


@refusal(485, "on every element kind", ValidationError, "Address.from_dict")
def a_dict_in_a_process_manager(domain):
    _delivery(domain, address={"city": "Pune"})


@refusal(485, "on every element kind", ValidationError, "Address.from_dict")
def a_dict_assigned_in_a_process_manager(domain):
    _delivery(domain).address = {"city": "Pune"}


# Decision 9


@refusal(
    518, "`field()` has no `references` argument", TypeError, "shared identifier type"
)
def the_references_argument(domain):
    field(references="Customer")


# Decision 10


@refusal(545, "`referenced_as` is removed", TypeError, 'sa.Column("full_name")')
def the_removed_referenced_as(domain):
    field(referenced_as="full_name")


def _with_option(base: type, options: dict[str, Any], domain: Any) -> None:
    class Record(base, **options):
        code: str = field(identifier=True, max_length=8)

    _init(domain, Record)


RAW_INDEX = Index.from_sql("postgresql", "CREATE INDEX ix_code ON record (code)")
STORAGE_ELEMENTS: list[tuple[str, type, dict[str, Any]]] = [
    ("an-aggregate", Aggregate, {}),
    ("an-entity", Entity, {"part_of": "Order"}),
    ("a-projection", Projection, {}),
]

CASES += [
    Case(
        f"{option.replace('_', '-')}-on-{name}",
        549,
        quote,
        partial(_with_option, base, {**required, option: value}),
        raises,
        fix,
    )
    for option, value, quote, raises, fix in [
        (
            "schema_name",
            "records",
            "`schema_name`",
            ConfigurationError,
            '(DatabaseModel, part_of=Record, schema_name="...")',
        ),
        (
            "indexes",
            [RAW_INDEX],
            "`Index.from_sql`",
            IncorrectUsageError,
            "(DatabaseModel, part_of=Record)",
        ),
    ]
    for name, base, required in STORAGE_ELEMENTS
]


@refusal(
    563,
    '`filter(shipping_address_city="Pune")`',
    KeyError,
    "shipping_address__city",
)
def a_flattened_query_key(domain):
    _init(domain, Customer, Address)
    domain.repository_for(Customer).query.filter(shipping_address_city="Pune").all()


class CustomerModel(DatabaseModel, part_of=Customer, database_type="memory"):
    name = "full_name"


@refusal(563, "stored name is never a query key", KeyError, "the domain name: `name`")
def a_stored_name_as_a_query_key(domain):
    _init(domain, Customer, Address, CustomerModel)
    domain.repository_for(Customer).query.filter(full_name="Ann").all()


# Decision 11


@refusal(582, "`init=False` key", ValidationError, "rebuild=True")
def an_init_false_key_in_create_mode(domain):
    class Cart(Aggregate):
        stage: Stage = field(default=Stage.DRAFT, init=False)

    _init(domain, Cart)
    Cart.from_dict({"stage": "PLACED"})


class Total(Aggregate):
    price: int

    @computed
    def total(self) -> int:
        return self.price * 2


@refusal(582, "a `@computed` key", ValidationError, "rebuild=True")
def a_computed_key_in_create_mode(domain):
    _init(domain, Total)
    Total.from_dict({"price": 1, "total": 2})


class Ticket(Aggregate):
    code: str = field(identifier=True, max_length=4)
    seats: int = field(max_value=9)

    @invariant.post
    def the_seats_are_even(self) -> None:
        if self.seats % 2:
            raise ValidationError({"seats": ["Book an even number of seats"]})


@refusal(589, "run every field check", ValidationError, "less than or equal to 9")
def from_dict_with_a_value_a_field_refuses(domain):
    _init(domain, Ticket)
    Ticket.from_dict({"code": "A", "seats": 10}, rebuild=True)


@refusal(589, "every `post` invariant", ValidationError, "Book an even number")
def from_dict_with_a_value_an_invariant_refuses(domain):
    _init(domain, Ticket)
    Ticket.from_dict({"code": "A", "seats": 3}, rebuild=True)


def _load_ticket(seats: int, domain: Any) -> None:
    """Load a ticket whose stored row holds ``seats``."""
    _init(domain, Ticket)
    repository = domain.repository_for(Ticket)
    repository.add(Ticket(code="A", seats=2))
    dao = repository._dao
    provider = provider_adapter(domain)
    session = provider.new_session()
    row = session._db["data"][dao.schema_name]["A"]
    session.write(dao.schema_name, "A", {**row, "seats": seats})
    provider.commit(session)
    repository.get("A")


CASES += [
    Case(
        f"a-load-of-a-value-{check}-refuses",
        588,
        "A load by the repository",
        partial(_load_ticket, seats),
        ValidationError,
        fix,
    )
    for check, seats, fix in [
        ("a-field", 10, "less than or equal to 9"),
        ("an-invariant", 3, "Book an even number"),
    ]
]


class SeatsSold(Event, part_of="Hall"):
    hall_id: str = field(identifier=True)
    seats: int


class Hall(Aggregate, event_sourced=True):
    hall_id: str = auto(identifier=True)
    seats: int = field(default=0, max_value=9)

    @apply
    def sold(self, event: SeatsSold):
        self.hall_id = event.hall_id
        self.seats = event.seats

    @invariant.post
    def the_seats_are_even(self) -> None:
        if self.seats % 2:
            raise ValidationError({"seats": ["Sell an even number of seats"]})


def _rebuild_hall(seats: int, domain: Any) -> None:
    _init(domain, Hall, SeatsSold)
    Hall.from_events([SeatsSold(hall_id="1", seats=seats)])


CASES += [
    Case(
        f"a-rebuild-with-a-value-{check}-refuses",
        588,
        "an event-sourced rebuild",
        partial(_rebuild_hall, seats),
        ValidationError,
        fix,
    )
    for check, seats, fix in [
        ("a-field", 10, "less than or equal to 9"),
        ("an-invariant", 3, "Sell an even number"),
    ]
]


@refusal(
    598,
    "still holds `None` after the events raises",
    ValidationError,
    "its `@apply` method must set it",
)
def a_rebuilt_field_that_still_holds_none(domain):
    _init(domain, Account, AccountOpened)
    Account.from_events([AccountOpened(account_id="1")])


# Decision 12


@refusal(625, "`Order(total=5)`", ValidationError, "Remove it")
def a_computed_value_passed_to_the_constructor(domain):
    _init(domain, Total)
    Total(price=1, total=5)


@refusal(
    625,
    "`order.total = 5`",
    InvalidOperationError,
    "Change the fields that its method reads",
)
def an_assigned_computed_value(domain):
    _init(domain, Total)
    Total(price=1).total = 5


@refusal(627, "is one of decision 1's types", IncorrectUsageError, "`list[T]`")
def a_computed_value_of_another_type(domain):
    class Cart(Aggregate):
        @computed
        def size(self) -> tuple[int, int]:
            return (1, 2)


@refusal(627, "A method with no", IncorrectUsageError, "Annotate the type it returns")
def a_computed_method_with_no_return_annotation(domain):
    class Cart(Aggregate):
        @computed
        def total(self):
            return 1


@refusal(628, "stacked on `@property`", IncorrectUsageError, "Write `@computed` alone")
def computed_stacked_on_a_property(domain):
    class Cart(Aggregate):
        @computed
        @property
        def total(self) -> int:
            return 1


@refusal(
    630,
    "raises at class creation on an event",
    IncorrectUsageError,
    "Declare `total` with `@property`",
)
def a_computed_value_on_an_event(domain):
    class OrderPlaced(Event):
        @computed
        def total(self) -> int:
            return 1


# Decision 13


@refusal(648, "names the missing option", IncorrectUsageError, "Set `converter` too")
def a_serializer_with_no_converter(domain):
    class Cart(Aggregate):
        coupon: CouponCode = field(serializer=dump_coupon)


@refusal(648, "names the missing option", IncorrectUsageError, "Set `serializer` too")
def a_converter_with_no_serializer(domain):
    class Cart(Aggregate):
        coupon: CouponCode = field(converter=CouponCode)


@refusal(654, "names `validators=[...]`", IncorrectUsageError, "validators=[...]")
def a_converter_on_a_legal_type(domain):
    class Cart(Aggregate):
        code: str = field(converter=str.lower)


@refusal(654, "names `validators=[...]`", IncorrectUsageError, "validators=[...]")
def a_serializer_on_a_legal_type(domain):
    class Cart(Aggregate):
        code: str = field(serializer=str.lower)


@refusal(656, "such as a lambda", IncorrectUsageError, "-> str")
def a_serializer_with_no_return_annotation(domain):
    class Cart(Aggregate):
        coupon: CouponCode = field(
            converter=CouponCode, serializer=lambda coupon: coupon.value
        )


def _dump_parts(coupon: CouponCode) -> tuple[str, str]:
    return (coupon.value, "")


@refusal(
    657, "whose return annotation is outside decision 1's", IncorrectUsageError, "`str`"
)
def a_serializer_that_returns_another_type(domain):
    class Cart(Aggregate):
        coupon: CouponCode = field(converter=CouponCode, serializer=_dump_parts)


@refusal(
    658,
    "`choices` with a `converter` raises",
    IncorrectUsageError,
    "raise `ValueError` in the converter",
)
def choices_with_a_converter(domain):
    class Cart(Aggregate):
        coupon: CouponCode = field(
            converter=CouponCode, serializer=dump_coupon, choices=["X"]
        )


@refusal(
    663,
    "No Pydantic name is legal on a domain field",
    IncorrectUsageError,
    "state its rules in `field(...)`",
)
def a_pydantic_field_call(domain):
    class Cart(Aggregate):
        code: str = pydantic.Field(max_length=5)


# Decision 15


MODEL = """aggregate Order:
    field number: {kind}
"""


def _parse_model_with(kind: str, domain: Any) -> None:
    parse_model(MODEL.format(kind=kind))


CASES += [
    Case(
        f"the-grammar-type-{kind}",
        724,
        f"`{kind}`",
        partial(_parse_model_with, kind),
        ModelParseError,
        "write 'string'",
    )
    for kind in ("text", "identifier")
]


# Decision 16, with the removed names that decisions 8 and 13 state


def _import(name: str, domain: Any, module: str = "protean.fields") -> None:
    exec(f"from {module} import {name}", {})


REMOVED += [
    RemovedName(name, line, quote, partial(_import, name), ImportError, use, fix)
    for name, line, quote, use, fix in [
        ("String", 732, "`String`", "number = String", "number: str"),
        ("Integer", 732, "`Integer`", "quantity = Integer", "quantity: int"),
        ("HasMany", 732, "`HasMany`", "items = HasMany", "items: list[Item]"),
        ("Text", 733, "rest)", "note = Text", "note: str"),
        ("Float", 733, "rest)", "weight = Float", "weight: float"),
        ("Decimal", 733, "rest)", "total = Decimal", "total: decimal.Decimal"),
        ("Boolean", 733, "rest)", "paid = Boolean", "paid: bool"),
        ("Date", 733, "rest)", "due = Date", "due: datetime.date"),
        (
            "DateTime",
            733,
            "rest)",
            "placed_at = DateTime",
            "placed_at: datetime.datetime",
        ),
        ("List", 733, "rest)", "tags = List", "tags: list[str]"),
        ("Dict", 733, "rest)", "extra = Dict", "extra: dict[str, Any]"),
        ("Status", 733, "rest)", "stage = Status", "field(transitions="),
        ("HasOne", 733, "rest)", "receipt = HasOne", '"Receipt | None"'),
        ("Reference", 733, "rest)", "order = Reference", "Delete this line."),
        ("ValueObject", 733, "rest)", "billing_address =", "billing_address: Address"),
        ("Auto", 733, "`Auto`", "serial = Auto", "auto()"),
        ("Identifier", 733, "`Identifier`", "number = Identifier", "identifier=True"),
        ("Custom", 660, "`Custom`", "coupon = Custom", "`converter` and `serializer`"),
        ("Field", 660, "`Field`", "from protean.fields import (", "Remove the import."),
        (
            "FieldBase",
            660,
            "`FieldBase`",
            "from protean.fields import (",
            "Remove the import.",
        ),
        (
            "ValueObjectFromEntity",
            498,
            "`ValueObjectFromEntity`",
            "item = ValueObjectFromEntity",
            "adds the class `ItemValueObject`",
        ),
    ]
]
REMOVED.append(
    RemovedName(
        "value_object_from_entity",
        498,
        "`value_object_from_entity()`",
        partial(_import, "value_object_from_entity", module="protean"),
        ImportError,
        "ItemPayload = value_object_from_entity",
        "class ItemPayload(ValueObject):",
    )
)


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.id)
def test_the_message_names_the_fix(case, test_domain):
    with pytest.raises(case.raises) as exc:
        case.trigger(test_domain)

    assert type(exc.value) is case.raises
    assert case.fix in str(exc.value)


@pytest.fixture(scope="module")
def upgrade_findings(tmp_path_factory) -> list[dict[str, str]]:
    """Return what ``protean upgrade --check`` lists for a use of each removed name."""
    # Beside Protean's own source the command reads ``protean`` as part of the project.
    module = tmp_path_factory.mktemp("removed_names") / REMOVED_FORMS.name
    shutil.copy(REMOVED_FORMS, module)
    result = upgrade("--check", module, "--format", "json")
    assert result.exit_code == 1, result.stdout
    return json.loads(result.stdout)


@pytest.mark.parametrize("removed", REMOVED, ids=lambda removed: removed.name)
def test_upgrade_names_the_fix_for_a_removed_name(
    removed, test_domain, upgrade_findings
):
    with pytest.raises(removed.raises) as exc:
        removed.trigger(test_domain)
    source = REMOVED_FORMS.read_text(encoding="utf-8").splitlines()
    [number] = [
        number
        for number, line in enumerate(source, start=1)
        if line.strip().startswith(removed.use)
    ]

    assert type(exc.value) is removed.raises
    assert removed.fix in " ".join(
        finding["remediation"]
        for finding in upgrade_findings
        if finding["element"].endswith(f"shop.py:{number}")
    )


def test_each_case_is_listed_once():
    ids = [case.id for case in CASES] + [removed.name for removed in REMOVED]

    assert ids
    assert len(ids) == len(set(ids))


def test_each_adr_line_holds_its_quote():
    lines = ADR.read_text(encoding="utf-8").splitlines()
    moved = [
        f"line {case.line} holds no {case.quote!r}"
        for case in [*CASES, *REMOVED]
        if case.quote not in lines[case.line - 1]
    ]

    assert CASES
    assert moved == []
