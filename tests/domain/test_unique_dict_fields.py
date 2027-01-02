"""``domain.init()`` refuses uniqueness over a dict field on every database."""

from typing import Any

import pytest

from protean import Aggregate, Domain, Entity, Index, Projection, Q, ValueObject
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import FieldSpec, auto, field


class Hours:
    """A class with no legal field type of its own, stored as a dict."""

    def __init__(self, opens: dict[str, int]) -> None:
        self.opens = opens


def read_hours(value: Any) -> Hours:
    return value if isinstance(value, Hours) else Hours(value)


def write_hours(hours: Hours) -> dict[str, Any]:
    return dict(hours.opens)


def register_aggregate(domain, annotation, default=None, **options):
    class Shop(Aggregate, **options):
        name: str = field(max_length=50)
        opens: annotation
        if default is not None:
            opens = default

    domain.register(Shop)
    return Shop


def register_entity(domain, annotation, default=None, **options):
    class Mall(Aggregate):
        shops: list["Shop"] = field(default_factory=list)

    class Shop(Entity, part_of=Mall, **options):
        name: str = field(max_length=50)
        opens: annotation
        if default is not None:
            opens = default

    domain.register(Mall)
    domain.register(Shop)
    return Shop


def register_projection(domain, annotation, default=None, **options):
    class Shop(Projection, **options):
        shop_id: str = auto(identifier=True)
        name: str = field(max_length=50)
        opens: annotation
        if default is not None:
            opens = default

    domain.register(Shop)
    return Shop


def optional_dict(**arguments):
    return dict[str, int] | None, field(default=None, **arguments)


on_each_element = pytest.mark.parametrize(
    ("register", "kind"),
    [
        (register_aggregate, "Aggregate"),
        (register_entity, "Entity"),
        (register_projection, "Projection"),
    ],
)


def refusal(domain) -> str:
    with pytest.raises(IncorrectUsageError) as exc:
        domain.init(traverse=False)
    return str(exc.value)


class TestARefusedField:
    @on_each_element
    def test_an_annotated_dict(self, test_domain, register, kind):
        register(test_domain, *optional_dict(unique=True))

        assert refusal(test_domain) == (
            f"{kind} `Shop` declares the dict field `opens` with `unique=True`. "
            "The column that Protean creates for a dict cannot enforce uniqueness "
            "by the dict's value on any SQL database. Hold the keys that must be "
            "unique in a value object with required fields, and declare the value "
            "object field on `Shop` itself with `unique=True`."
        )

    @on_each_element
    def test_a_dict_field_spec(self, test_domain, register, kind):
        register(test_domain, FieldSpec(dict | list, default=dict, unique=True))

        assert f"{kind} `Shop` declares the dict field `opens`" in refusal(test_domain)

    @pytest.mark.parametrize(
        "annotation",
        [dict[str, Any] | list[Any], list[Any] | dict[str, Any]],
        ids=["dict first", "list first"],
    )
    def test_a_free_form_dict_or_list(self, test_domain, annotation):
        register_aggregate(test_domain, annotation, field(unique=True))

        assert "declares the dict field `opens`" in refusal(test_domain)

    def test_a_class_whose_serializer_returns_a_dict(self, test_domain):
        class Shop(Aggregate):
            opens: Hours = field(
                converter=read_hours, serializer=write_hours, unique=True
            )

        test_domain.register(Shop)

        assert "declares the dict field `opens`" in refusal(test_domain)

    def test_a_cache_backed_projection(self, test_domain):
        register_projection(test_domain, *optional_dict(unique=True), cache="default")

        assert "Projection `Shop` declares the dict field `opens`" in refusal(
            test_domain
        )

    def test_a_field_inherited_from_an_abstract_aggregate(self, test_domain):
        class Venue(Aggregate, abstract=True):
            opens: dict[str, int] | None = field(default=None, unique=True)

        class Shop(Venue):
            name: str = field(max_length=50)

        test_domain.register(Shop)

        assert "Aggregate `Shop` declares the dict field `opens`" in refusal(
            test_domain
        )

    def test_domain_check_reports_the_error(self, test_domain):
        register_aggregate(test_domain, *optional_dict(unique=True))

        report = test_domain.check(traverse=False)

        assert report["status"] == "fail"
        assert ["dict field `opens`" in str(e) for e in report["errors"]] == [True]


class TestARefusedIndex:
    @on_each_element
    def test_a_unique_index_over_a_dict(self, test_domain, register, kind):
        register(test_domain, *optional_dict(), indexes=[Index("opens", unique=True)])

        assert refusal(test_domain) == (
            f"Index `Index('opens')` on {kind} `Shop` sets `unique=True` and names "
            "`opens`, a dict field. The column that Protean creates for a dict "
            "cannot enforce uniqueness by the dict's value on any SQL database. Hold "
            "the keys that must be unique in a value object with required fields, and "
            "declare the value object field on `Shop` itself with `unique=True`, or "
            "name its attributes in the index."
        )

    @pytest.mark.parametrize(
        "index",
        [
            Index("name", "opens", unique=True),
            Index("opens", unique=True, where=Q(name="Corner Shop")),
        ],
        ids=["composite", "partial"],
    )
    def test_a_composite_or_partial_index(self, test_domain, index):
        register_aggregate(test_domain, *optional_dict(), indexes=[index])

        assert "names `opens`, a dict field" in refusal(test_domain)

    def test_a_dict_inside_a_value_object(self, test_domain):
        class Timetable(ValueObject):
            opens: dict[str, int]

        class Shop(Aggregate, indexes=[Index("timetable__opens", unique=True)]):
            timetable: Timetable

        test_domain.register(Timetable)
        test_domain.register(Shop)

        assert (
            "names `timetable__opens`, which stores the value object field "
            "`Timetable.opens`, a dict field"
        ) in refusal(test_domain)

    @pytest.mark.parametrize("levels", [1, 2])
    def test_a_dict_inside_a_nested_value_object(self, test_domain, levels):
        class Geo(ValueObject):
            code: str = field(max_length=5)
            tags: dict[str, int] | None = None

        class Berth(ValueObject):
            geo: Geo

        nested = Geo if levels == 1 else Berth

        class Ship(ValueObject):
            place: nested

        class Shop(Aggregate, indexes=[Index("ship__place", unique=True)]):
            ship: Ship

        for element in (Geo, Berth, Ship, Shop):
            test_domain.register(element)

        assert (
            "names `ship__place`, which stores the value object field `Ship.place`, "
            "a value object that holds the dict field `Geo.tags`. The column that "
            "Protean creates for a dict cannot enforce uniqueness by the dict's value "
            "on any SQL database."
        ) in refusal(test_domain)

    @pytest.mark.parametrize("items", ["value objects", "dicts"])
    def test_a_list_of_dicts_inside_a_nested_value_object(self, test_domain, items):
        class Leaf(ValueObject):
            tags: dict[str, int] | None = None

        class Geo(ValueObject):
            leaves: list[Leaf] if items == "value objects" else list[dict[str, Any]]

        class Ship(ValueObject):
            place: Geo

        class Shop(Aggregate, indexes=[Index("ship__place", unique=True)]):
            ship: Ship

        for element in (Leaf, Geo, Ship, Shop):
            test_domain.register(element)

        assert "a value object that holds the list field `Geo.leaves`." in refusal(
            test_domain
        )

    def test_the_second_unique_index_names_the_dict(self, test_domain):
        register_aggregate(
            test_domain,
            *optional_dict(),
            indexes=[Index("name", unique=True), Index("opens", unique=True)],
        )

        assert "names `opens`, a dict field" in refusal(test_domain)


@pytest.fixture(params=["memory", pytest.param("sqlite", marks=pytest.mark.sqlite)])
def stored_domain(request):
    """Yield a domain on the memory database, then one on SQLite."""
    domain = Domain(name="Shops")
    if request.param == "sqlite":
        domain.config["databases"]["default"] = {
            "provider": "sqlite",
            "database_uri": "sqlite:///:memory:",
        }
    yield domain
    domain.close()


@pytest.mark.no_test_domain
class TestAnAcceptedDict:
    @pytest.mark.parametrize(
        "indexes",
        [
            [],
            [Index("opens")],
            [Index("name", unique=True, include=("opens",))],
        ],
        ids=["no index", "plain index", "included in a unique index"],
    )
    def test_it_saves_and_reads_back(self, stored_domain, indexes):
        Shop = register_aggregate(stored_domain, *optional_dict(), indexes=indexes)
        stored_domain.init(traverse=False)

        with stored_domain.domain_context():
            stored_domain.setup_database()
            repo = stored_domain.repository_for(Shop)
            shop = Shop(name="Corner Shop", opens={"mon": 9})
            repo.add(shop)

            assert repo.get(shop.id).opens == {"mon": 9}

    def test_a_unique_scalar_beside_it(self, stored_domain):
        class Shop(Aggregate):
            code: str = field(max_length=10, unique=True)
            opens: dict[str, int] | None = None

        stored_domain.register(Shop)
        stored_domain.init(traverse=False)

        with stored_domain.domain_context():
            stored_domain.setup_database()
            repo = stored_domain.repository_for(Shop)
            repo.add(Shop(code="A1", opens={"mon": 9}))
            repo.add(Shop(code="A2", opens={"mon": 9}))
            with pytest.raises(ValidationError) as exc:
                repo.add(Shop(code="A1", opens={"mon": 10}))

        assert "code" in exc.value.messages

    def test_a_unique_value_object_in_place_of_the_dict(self, stored_domain):
        class Slot(ValueObject):
            day: str = field(max_length=3)
            hour: int

        class Booking(Aggregate):
            slot: Slot = field(unique=True)

        stored_domain.register(Slot)
        stored_domain.register(Booking)
        stored_domain.init(traverse=False)

        with stored_domain.domain_context():
            stored_domain.setup_database()
            repo = stored_domain.repository_for(Booking)
            repo.add(Booking(slot=Slot(day="mon", hour=9)))
            repo.add(Booking(slot=Slot(day="mon", hour=10)))
            with pytest.raises(ValidationError):
                repo.add(Booking(slot=Slot(day="mon", hour=9)))

            assert repo.query.all().total == 2


class TestAFieldOutsideTheRule:
    def test_a_dict_identifier(self, test_domain):
        Shop = register_aggregate(
            test_domain, FieldSpec(dict | list, default=dict, identifier=True)
        )

        test_domain.init(traverse=False)

        assert test_domain.repository_for(Shop) is not None

    @pytest.mark.parametrize("unique", [True, False])
    def test_an_index_on_a_nested_value_object(self, test_domain, unique):
        class Geo(ValueObject):
            code: str = field(max_length=5)
            tags: dict[str, int] | None = None

        class Plain(ValueObject):
            code: str = field(max_length=5)

        nested = Plain if unique else Geo

        class Ship(ValueObject):
            place: nested

        class Shop(Aggregate, indexes=[Index("ship__place", unique=unique)]):
            ship: Ship

        for element in (Geo, Plain, Ship, Shop):
            test_domain.register(element)

        assert test_domain.check(traverse=False)["errors"] == []

    def test_an_index_on_a_value_object_that_embeds_itself(self, test_domain):
        class Node(ValueObject):
            code: str = field(max_length=5)
            parent: "Node | None" = None

        class Shop(Aggregate, indexes=[Index("node__parent", unique=True)]):
            node: Node

        test_domain.register(Node)
        test_domain.register(Shop)

        assert test_domain.check(traverse=False)["errors"] == []

    def test_a_unique_dict_on_an_abstract_aggregate_alone(self, test_domain):
        class Venue(Aggregate, abstract=True):
            opens: dict[str, int] | None = field(default=None, unique=True)

        test_domain.init(traverse=False)

        assert Venue.meta_.abstract
        assert test_domain.check(traverse=False)["errors"] == []

    @pytest.mark.no_test_domain
    def test_the_dict_fields_of_the_outbox(self):
        domain = Domain(name="Shops")
        domain.config["enable_outbox"] = True
        domain.config["server"]["default_subscription_type"] = "stream"
        domain.config["outbox"]["enabled"] = True
        try:
            Shop = register_aggregate(domain, *optional_dict())

            domain.init(traverse=False)

            with domain.domain_context():
                assert domain.repository_for(Shop) is not None
                assert domain._get_outbox_repo("default") is not None
        finally:
            domain.close()


class TestAnEventSourcedElement:
    def test_a_unique_index_raises_the_event_sourcing_error(self, test_domain):
        register_aggregate(
            test_domain,
            *optional_dict(),
            event_sourced=True,
            indexes=[Index("opens", unique=True)],
        )

        assert "keeps one stream per aggregate" in refusal(test_domain)

    def test_a_unique_field_on_an_entity_raises_the_event_sourcing_error(
        self, test_domain
    ):
        class Mall(Aggregate, event_sourced=True):
            shops: list["Shop"] = field(default_factory=list)

        class Shop(Entity, part_of=Mall):
            opens: dict[str, int] | None = field(default=None, unique=True)

        test_domain.register(Mall)
        test_domain.register(Shop)

        message = refusal(test_domain)
        assert "event-sourced" in message
        assert "dict field" not in message

    @pytest.mark.parametrize("declared", ["index", "field"])
    def test_domain_check_reports_only_the_event_sourcing_error(
        self, test_domain, declared
    ):
        class Mall(Aggregate, event_sourced=True):
            shops: list["Shop"] = field(default_factory=list)

        indexes = [Index("opens", unique=True)] if declared == "index" else []

        class Shop(Entity, part_of=Mall, indexes=indexes):
            opens: dict[str, int] | None = field(
                default=None, unique=declared == "field"
            )

        test_domain.register(Mall)
        test_domain.register(Shop)

        errors = [str(e) for e in test_domain.check(traverse=False)["errors"]]

        assert len(errors) == 1
        assert "belongs to the event-sourced aggregate `Mall`" in errors[0]

    def test_a_unique_dict_identifier_is_refused(self, test_domain):
        class Shop(Aggregate, event_sourced=True):
            opens: FieldSpec(dict | list, default=dict, identifier=True, unique=True)

        test_domain.register(Shop)

        assert refusal(test_domain) == (
            "Aggregate `Shop` declares the dict field `opens` with `unique=True`. "
            "An identifier is unique without it, so remove `unique=True`."
        )


@pytest.mark.parametrize(
    ("indexes", "expected"),
    [
        (Index("opens", unique=True), "must be a list of Index"),
        (["opens"], "must contain Index instances"),
        ([Index("closes", unique=True)], "closes"),
    ],
    ids=["bare index", "string entry", "unknown name"],
)
def test_domain_check_reports_a_malformed_indexes_option_once(
    test_domain, indexes, expected
):
    register_aggregate(test_domain, *optional_dict(), indexes=indexes)

    errors = [str(e) for e in test_domain.check(traverse=False)["errors"]]

    assert len(errors) == 1
    assert expected in errors[0]


def test_domain_check_reports_a_dict_named_after_an_unknown_name(test_domain):
    register_aggregate(
        test_domain,
        *optional_dict(),
        indexes=[Index("closes", "opens", unique=True)],
    )

    errors = [str(e) for e in test_domain.check(traverse=False)["errors"]]

    assert len(errors) == 2
    assert "`closes` is not a field" in errors[0]
    assert "names `opens`, a dict field" in errors[1]
