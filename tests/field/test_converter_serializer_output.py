"""What a store, an event and a payload hold for a field with a converter and a serializer."""

import datetime
import uuid
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum, IntEnum, StrEnum
from typing import Annotated, Any, ForwardRef, NamedTuple

import pytest

from protean import Aggregate, Entity, Event, Q, ValueObject, apply
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import field
from protean.fields.resolved import serialize_custom_value
from protean.utils.reflection import fields
from tests.field.coupons import (
    CouponCode,
    dump_coupon,
    dump_coupon_number,
    make_coupon,
)


@dataclass(frozen=True)
class Held:
    """Holds the value its serializer returns."""

    value: Any


def hold(value: Any) -> Held:
    return Held(value)


def dump_str(held: Held) -> str:
    return held.value


def dump_int(held: Held) -> int:
    return held.value


def dump_float(held: Held) -> float:
    return held.value


def dump_decimal(held: Held) -> Decimal:
    return held.value


def dump_date(held: Held) -> datetime.date:
    return held.value


def dump_datetime(held: Held) -> datetime.datetime:
    return held.value


def dump_time(held: Held) -> datetime.time:
    return held.value


def dump_uuid(held: Held) -> uuid.UUID:
    return held.value


def dump_list(held: Held) -> list[Any]:
    return held.value


def dump_dict(held: Held) -> dict[str, Any]:
    return held.value


def dump_rows(held: Held) -> list[dict[str, Any]]:
    return held.value


def dump_either(held: Held) -> dict[str, Any] | list[Any]:
    return held.value


type Parts = Annotated[Held, field(converter=hold, serializer=dump_list)]
type Document = Annotated[Held, field(converter=hold, serializer=dump_dict)]
type PairedDocument = Annotated[
    LetterPair, field(converter=read_pair, serializer=dump_pair_document)
]
type Rows = Annotated[Held, field(converter=hold, serializer=dump_rows)]
type Either = Annotated[Held, field(converter=hold, serializer=dump_either)]
type Coupon = Annotated[
    CouponCode, field(converter=make_coupon, serializer=dump_coupon)
]
type NumberedCoupon = Annotated[
    CouponCode, field(converter=make_coupon, serializer=dump_coupon_number)
]


class LetterPair(NamedTuple):
    first: str
    second: str


def make_pair(value: str) -> LetterPair:
    return LetterPair(*value.split("-"))


def read_pair(value: dict[str, Any]) -> LetterPair:
    return LetterPair(*sorted(value, key=value.__getitem__))


def dump_pair_document(pair: LetterPair) -> dict[str, Any]:
    return {letter: index for index, letter in enumerate(pair)}


def dump_pair(pair: LetterPair) -> str:
    return "-".join(pair)


type Pair = Annotated[LetterPair, field(converter=make_pair, serializer=dump_pair)]


class Level(StrEnum):
    HIGH = "high"


class Rank(IntEnum):
    FIRST = 1


def declare(annotation: Any, value: Any = None) -> type:
    """Return an aggregate class ``Box`` with one field ``item``."""
    namespace: dict[str, Any] = {
        "__annotations__": {"item": annotation},
        "__module__": __name__,
    }
    if value is not None:
        namespace["item"] = value
    return type("Box", (Aggregate,), namespace)


@pytest.fixture
def box(test_domain):
    """Return a function that registers a ``Box`` and returns the class."""

    def build(annotation: Any, value: Any = None) -> type:
        cls = declare(annotation, value)
        test_domain.register(cls)
        test_domain.init(traverse=False)
        return cls

    return build


@pytest.fixture
def held_box(box):
    """Return a function that registers a ``Box`` whose item is a ``Held``."""

    def build(serializer: Any, **options: Any) -> type:
        return box(Held, field(converter=hold, serializer=serializer, **options))

    return build


NOON = datetime.datetime(2030, 1, 31, 12)


class TestOutputCheck:
    @pytest.mark.parametrize(
        ("serializer", "output", "kind"),
        [
            (dump_str, None, "NoneType"),
            (dump_str, 5, "int"),
            (dump_int, "5", "str"),
            (dump_int, True, "bool"),
            (dump_decimal, Decimal("NaN"), "Decimal"),
            (dump_date, NOON, "datetime"),
            (dump_time, datetime.time(12, tzinfo=datetime.UTC), "time"),
            (dump_list, ("a",), "tuple"),
            (dump_dict, {1: "a"}, "dict"),
        ],
    )
    def test_an_output_of_another_type_names_the_serializer(
        self, test_domain, held_box, serializer, output, kind
    ):
        cls = held_box(serializer)
        item = cls(item=Held(output))
        expected = (
            rf"The serializer `{serializer.__name__}` of `Held` returned a "
            rf"`{kind}` that does not fit its return annotation: \S"
        )
        with pytest.raises(IncorrectUsageError, match=expected):
            item.to_dict()
        repo = test_domain.repository_for(cls)
        with pytest.raises(IncorrectUsageError, match=expected):
            repo.add(item)
        assert repo.query.all().items == []

    @pytest.mark.parametrize(
        ("serializer", "output", "stored"),
        [
            (dump_float, 5, 5.0),
            (dump_float, Decimal("1.5"), 1.5),
            (dump_str, Level.HIGH, "high"),
            (dump_int, Rank.FIRST, 1),
        ],
    )
    def test_an_output_that_fits_becomes_the_stored_type(
        self, held_box, serializer, output, stored
    ):
        cls = held_box(serializer)
        result = serialize_custom_value(fields(cls)["item"], Held(output))
        assert result == stored
        assert type(result) is type(stored)

    def test_a_bound_checks_the_type_when_the_field_takes_a_value(self, held_box):
        cls = held_box(dump_int, min_value=1)
        assert cls(item=5).item == Held(5)
        with pytest.raises(IncorrectUsageError, match="`dump_int` of `Held`"):
            cls(item="5")

    def test_an_item_is_checked(self, box):
        cls = box(list[Parts])
        with pytest.raises(IncorrectUsageError, match="`dump_list` of `Held`"):
            cls(item=["text"]).to_dict()


class Depot(Aggregate):
    name: str


class Shelf(Entity, part_of=Depot):
    name: str


class TestRefusedClasses:
    @pytest.mark.parametrize(
        ("held", "reason"),
        [
            (Depot, "names the aggregate `Depot`"),
            (Shelf, "holds a child entity and declares `converter`"),
            (list, "is annotated `list`, which is not a legal field type"),
            (set, "is annotated `set`, which is not a legal field type"),
            (dict, "is annotated `dict`, which is not a legal field type"),
            (tuple, "is annotated `tuple`, which is not a legal field type"),
            (frozenset, "is annotated `frozenset`, which is not a legal field type"),
        ],
    )
    def test_both_options_do_not_make_the_class_legal(self, held, reason):
        options = field(converter=hold, serializer=dump_str)
        with pytest.raises(IncorrectUsageError, match=f"`item` of `Box` {reason}"):
            declare(held, options)

    @pytest.mark.parametrize("value", [bytearray(b"ab"), range(2), memoryview(b"ab")])
    def test_another_built_in_sequence_class_is_legal(self, box, value):
        cls = box(type(value), field(converter=hold, serializer=dump_str))
        assert cls(item=value).item is value

    def test_a_quoted_name_in_an_unquoted_type_raises_at_class_creation(self):
        options = field(converter=hold, serializer=dump_str)
        with pytest.raises(
            IncorrectUsageError, match="holds the quoted type `'Later'`"
        ):
            declare(ForwardRef("Later") | None, options)

    def test_an_enum_of_another_value_type_is_refused(self):
        options = field(converter=hold, serializer=dump_str)
        with pytest.raises(IncorrectUsageError, match="The values of `Ratio` are"):
            declare(Enum("Ratio", {"HALF": 0.5}), options)


class TestTimes:
    def test_a_naive_datetime_is_held_as_utc(self, test_domain, held_box):
        cls = held_box(dump_datetime)
        repo = test_domain.repository_for(cls)
        item = cls(item=Held(NOON))
        repo.add(item)
        aware = NOON.replace(tzinfo=datetime.UTC)
        assert repo.get(item.id).item == Held(aware)
        assert item.to_dict()["item"] == "2030-01-31T12:00:00+00:00"

    def test_an_aware_datetime_is_converted_to_utc(self, held_box):
        cls = held_box(dump_datetime)
        zone = datetime.timezone(datetime.timedelta(hours=2))
        local = NOON.replace(tzinfo=zone)
        assert cls(item=Held(local)).to_dict()["item"] == "2030-01-31T10:00:00+00:00"


class TestStoredForms:
    @pytest.mark.parametrize("stored", [{"a": 1}, ["a", 1]])
    def test_a_dict_or_a_list_is_a_stored_type(self, test_domain, held_box, stored):
        cls = held_box(dump_either)
        repo = test_domain.repository_for(cls)
        item = cls(item=Held(stored))
        repo.add(item)
        assert repo.get(item.id).item == Held(stored)

    @pytest.mark.parametrize(
        ("serializer", "empty"), [(dump_str, ""), (dump_list, []), (dump_dict, {})]
    )
    def test_a_required_field_stores_an_empty_output(
        self, test_domain, held_box, serializer, empty
    ):
        cls = held_box(serializer)
        repo = test_domain.repository_for(cls)
        item = cls(item=empty)
        repo.add(item)
        assert repo.get(item.id).item == Held(empty)
        assert item.to_dict()["item"] == empty

    def test_a_uuid_saves_filters_and_refuses_a_text_lookup(
        self, test_domain, held_box
    ):
        def read(value: Any) -> Held:
            return Held(value if isinstance(value, uuid.UUID) else uuid.UUID(value))

        class Tagged(Aggregate):
            item: Held = field(converter=read, serializer=dump_uuid)

        test_domain.register(Tagged)
        test_domain.init(traverse=False)
        repo = test_domain.repository_for(Tagged)
        tag = uuid.UUID("12345678-1234-5678-1234-567812345678")
        repo.add(Tagged(item=tag))
        found = repo.query.filter(item=Held(tag)).all().items
        assert [row.item for row in found] == [Held(tag)]
        assert found[0].to_dict()["item"] == str(tag)
        with pytest.raises(NotImplementedError, match="`item`"):
            repo.query.filter(item__icontains="1234").all()

    def test_an_instance_of_a_subclass_passes_through_and_serializes(self, box):
        class RushCode(CouponCode):
            pass

        cls = box(CouponCode, field(converter=make_coupon, serializer=dump_coupon))
        code = RushCode("SAVE10")
        assert cls(item=code).item is code
        assert cls(item=code).to_dict()["item"] == "SAVE10"

    def test_model_dump_gives_the_serialized_value(self, held_box, box):
        cls = held_box(dump_date)
        item = cls(item=datetime.date(2030, 1, 31))
        assert item.model_dump()["item"] == datetime.date(2030, 1, 31)
        assert item.model_dump(mode="json")["item"] == "2030-01-31"

    def test_two_instances_hold_separate_defaults(self, box):
        @dataclass
        class Tags:
            names: list[str]

        def dump_tags(tags: Tags) -> list[Any]:
            return tags.names

        cls = box(
            Tags, field(default=Tags(["a"]), converter=Tags, serializer=dump_tags)
        )
        first, second = cls(), cls()
        first.item.names.append("b")
        assert second.item.names == ["a"]
        assert cls().item.names == ["a"]

    def test_a_set_lists_an_equal_output_once(self, box):
        cls = box(set[NumberedCoupon])
        codes = {CouponCode("SAVE10"), CouponCode("CODE10"), CouponCode("SAVE20")}
        assert cls(item=codes).to_dict()["item"] == [10, 20]


class TestJsonItems:
    """An item whose serializer returns a dict or a list is never filtered alone."""

    @pytest.mark.parametrize(
        ("item", "stored"),
        [
            (Parts, [1, 2]),
            (Document, {"a": 1}),
            (Rows, [{"a": 1}]),
            (Either, {"a": 1}),
        ],
    )
    def test_items_save_and_reload(self, test_domain, box, item, stored):
        cls = box(list[item])
        repo = test_domain.repository_for(cls)
        saved = cls(item=[Held(stored)])
        repo.add(saved)
        assert repo.get(saved.id).item == [Held(stored)]
        assert saved.to_dict()["item"] == [stored]

    @pytest.mark.parametrize("lookup", ["exact", "in"])
    def test_a_set_filter_ignores_the_key_order_of_an_item(
        self, test_domain, box, lookup
    ):
        cls = box(set[PairedDocument])
        repo = test_domain.repository_for(cls)
        saved = {LetterPair("z", "a"), LetterPair("m", "n")}
        repo.add(cls(item=saved))
        repo.add(cls(item={LetterPair("m", "n")}))
        for wanted in (
            saved,
            [{"z": 0, "a": 1}, {"m": 0, "n": 1}],
            [{"a": 1, "z": 0}, {"n": 1, "m": 0}],
        ):
            value = [wanted] if lookup == "in" else wanted
            found = repo.query.filter(**{f"item__{lookup}": value}).all().items
            assert [row.item for row in found] == [saved], wanted

    def test_a_set_filter_with_an_item_outside_json_matches_nothing(
        self, test_domain, box
    ):
        cls = box(set[PairedDocument])
        repo = test_domain.repository_for(cls)
        repo.add(cls(item={LetterPair("z", "a")}))
        assert repo.query.filter(item=[{"z": NOON}]).all().items == []

    @pytest.mark.parametrize("wrap", [dict, Q], ids=["keyword", "Q"])
    @pytest.mark.parametrize("collection", [list, set])
    @pytest.mark.parametrize(
        ("lookup", "value"),
        [
            ("exact", Held([1])),
            ("in", [Held([1])]),
            ("in", [[Held([1])], Held([1])]),
            ("in", Held([[1]])),
        ],
    )
    def test_one_item_is_not_the_whole_collection(
        self, test_domain, box, collection, lookup, value, wrap
    ):
        query = test_domain.repository_for(box(collection[Parts])).query
        predicate = wrap(**{f"item__{lookup}": value})
        expected = f"`{lookup}` on `item` compares the whole collection"
        with pytest.raises(IncorrectUsageError, match=expected):
            query.filter(**predicate) if wrap is dict else query.filter(predicate)

    @pytest.mark.parametrize("lookup", ["exact", "in"])
    def test_a_tuple_instance_is_not_the_whole_collection(
        self, test_domain, box, lookup
    ):
        query = test_domain.repository_for(box(list[PairedDocument])).query
        pair = LetterPair("a", "b")
        value = [pair] if lookup == "in" else pair
        with pytest.raises(IncorrectUsageError, match="compares the whole collection"):
            query.filter(**{f"item__{lookup}": value})

    def test_a_column_of_an_embedded_value_object_refuses_one_item(
        self, test_domain, box
    ):
        class Label(ValueObject):
            parts: list[Parts]

        test_domain.register(Label)
        query = test_domain.repository_for(box(Label)).query
        with pytest.raises(IncorrectUsageError, match="compares the whole collection"):
            query.filter(item__parts=Held([1]))

    def test_an_instance_whose_serializer_returns_a_list_is_the_whole_value(
        self, test_domain, held_box
    ):
        cls = held_box(dump_list)
        repo = test_domain.repository_for(cls)
        repo.add(cls(item=[1]))
        repo.add(cls(item=[2]))
        for filters in (
            {"item": Held([1])},
            {"item": [1]},
            {"item__in": [Held([1])]},
            {"item__in": [[1]]},
        ):
            found = repo.query.filter(**filters).all().items
            assert [row.item for row in found] == [Held([1])], filters
        with pytest.raises(IncorrectUsageError, match="takes a list of collections"):
            repo.query.filter(item__in=Held([[1]]))

    @pytest.mark.parametrize("item", [Parts, Document, Rows, Either])
    @pytest.mark.parametrize(
        ("lookup", "value"), [("any", [1]), ("overlap", [[1]]), ("contains", [[1]])]
    )
    def test_a_lookup_by_item_is_refused(self, test_domain, box, item, lookup, value):
        query = test_domain.repository_for(box(list[item])).query
        expected = f"Lookup `{lookup}` on `item` is not supported: the serializer"
        filters = {f"item__{lookup}": value}
        with pytest.raises(NotImplementedError, match=expected):
            query.filter(**filters).all()
        with pytest.raises(NotImplementedError, match=expected):
            query.filter(Q(**filters)).all()

    def test_a_list_that_is_the_whole_stored_value_refuses_a_lookup_by_item(
        self, test_domain, held_box
    ):
        query = test_domain.repository_for(held_box(dump_list)).query
        with pytest.raises(NotImplementedError, match="is a free-form list"):
            query.filter(item__any="a").all()

    def test_a_column_of_an_embedded_value_object_refuses_a_lookup_by_item(
        self, test_domain, box
    ):
        class Label(ValueObject):
            parts: list[Parts]

        test_domain.register(Label)
        query = test_domain.repository_for(box(Label)).query
        with pytest.raises(NotImplementedError, match="the serializer of"):
            query.filter(item__parts__any=[1]).all()


class TestPredicates:
    def test_a_q_takes_an_instance_in_each_collection_lookup(self, test_domain, box):
        cls = box(list[Coupon])
        repo = test_domain.repository_for(cls)
        repo.add(cls(item=["SAVE10"]))
        repo.add(cls(item=["SAVE30"]))
        code = CouponCode("SAVE10")
        for predicate in (
            Q(item=[code]),
            Q(item__any=code),
            Q(item__contains=[code]),
            Q(item__overlap=[code]),
        ):
            found = repo.query.filter(predicate).all().items
            assert [row.item for row in found] == [[code]], predicate

    @pytest.mark.parametrize("wrap", [dict, Q], ids=["keyword", "Q"])
    def test_an_instance_that_is_a_tuple_is_one_item(self, test_domain, box, wrap):
        cls = box(list[Pair])
        repo = test_domain.repository_for(cls)
        repo.add(cls(item=["a-b"]))
        repo.add(cls(item=["c-d"]))
        predicate = wrap(item__contains=[LetterPair("a", "b")])
        query = repo.query
        found = query.filter(**predicate) if wrap is dict else query.filter(predicate)
        assert [row.item for row in found.all().items] == [[LetterPair("a", "b")]]


class LedgerOpened(Event, part_of="Ledger"):
    ledger_id: str = field(identifier=True)
    coupon: Coupon


class CouponSpent(Event, part_of="Ledger"):
    ledger_id: str = field(identifier=True)
    coupon: Coupon


class Ledger(Aggregate, event_sourced=True):
    coupon: Coupon
    used: list[Coupon] = field(default_factory=list)

    @classmethod
    def open(cls, coupon: Any) -> "Ledger":
        ledger = cls._create_new()
        ledger.raise_(LedgerOpened(ledger_id=ledger.id, coupon=coupon))
        return ledger

    def use(self, coupon: Any) -> None:
        self.raise_(CouponSpent(ledger_id=self.id, coupon=coupon))

    @apply
    def on_opened(self, event: LedgerOpened) -> None:
        self.id = event.ledger_id
        self.coupon = event.coupon

    @apply
    def on_spent(self, event: CouponSpent) -> None:
        self.used = [*(self.used or []), event.coupon]


class TestEventSourcing:
    def test_replay_and_a_snapshot_give_equal_values(self, test_domain):
        test_domain.register(Ledger)
        test_domain.register(LedgerOpened)
        test_domain.register(CouponSpent)
        test_domain.init(traverse=False)
        repo = test_domain.repository_for(Ledger)
        ledger = Ledger.open("SAVE10")
        ledger.use(CouponCode("SAVE20"))
        repo.add(ledger)

        replayed = repo.get(ledger.id)
        assert replayed.coupon == CouponCode("SAVE10")
        assert replayed.used == [CouponCode("SAVE20")]

        assert test_domain.create_snapshot(Ledger, ledger.id) is True
        snapshot = test_domain.event_store._adapter.get_last_stream_message(
            f"{Ledger.meta_.stream_category}:snapshot-{ledger.id}"
        )
        assert snapshot["data"]["coupon"] == "SAVE10"
        assert snapshot["data"]["used"] == ["SAVE20"]
        restored = repo.get(ledger.id)
        assert restored.coupon == CouponCode("SAVE10")
        assert restored.used == [CouponCode("SAVE20")]


class TestConverterErrors:
    def test_a_protean_validation_error_keeps_its_own_keys(self, box):
        def refuse(value: Any) -> CouponCode:
            raise ValidationError({"code": ["is unknown"]})

        cls = box(CouponCode, field(converter=refuse, serializer=dump_coupon))
        with pytest.raises(ValidationError) as exc:
            cls(item="SAVE10")
        assert exc.value.messages == {"code": ["is unknown"]}

    def test_a_bound_takes_the_text_of_a_plain_field(self, box):
        options = {"converter": make_coupon, "serializer": dump_coupon_number}
        cls = box(CouponCode, field(max_value=5, **options))
        with pytest.raises(ValidationError) as exc:
            cls(item="SAVE10")
        plain = declare(int, field(max_value=5))
        with pytest.raises(ValidationError) as plain_exc:
            plain(item=10)
        assert exc.value.messages == plain_exc.value.messages

    def test_error_messages_replace_the_text_of_a_bound(self, box):
        cls = box(
            CouponCode,
            field(
                converter=make_coupon,
                serializer=dump_coupon_number,
                max_value=5,
                error_messages={"max_value": "Too much"},
            ),
        )
        with pytest.raises(ValidationError) as exc:
            cls(item="SAVE10")
        assert exc.value.messages == {"item": ["Too much"]}
