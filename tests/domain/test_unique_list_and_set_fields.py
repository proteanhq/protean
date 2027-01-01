"""``domain.init()`` refuses uniqueness over a list or set field on every database."""

from typing import Annotated, Any

import pytest
from pydantic import BaseModel, Field

from protean import Aggregate, Domain, Entity, Index, Projection, Q, ValueObject
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import FieldSpec, ValueObjectList, auto, field
from protean.fields.resolved import stored_type_members
from protean.utils.reflection import declared_fields

type Members = list[str]
type Badges = set[str]
type Scores = dict[str, int]
type Squad = Members
type Nested = Nested | list[str]
type Possibly[T] = T | None
type Same[T] = T
type Several[T] = list[T]
type Label = str
type Unresolved = MissingName  # noqa: F821


class Route:
    """A class with no legal field type of its own, stored as a list."""

    def __init__(self, stops: list[str]) -> None:
        self.stops = stops


def read_route(value: Any) -> Route:
    return value if isinstance(value, Route) else Route(value)


def write_route(route: Route) -> list[Any]:
    return list(route.stops)


class Seat(ValueObject):
    row: str = field(max_length=3)


def register_aggregate(domain, annotation, default=None, **options):
    class Team(Aggregate, **options):
        name: str = field(max_length=50)
        members: annotation
        if default is not None:
            members = default

    domain.register(Team)
    return Team


def register_entity(domain, annotation, default=None, **options):
    class League(Aggregate):
        teams: list["Team"] = field(default_factory=list)

    class Team(Entity, part_of=League, **options):
        name: str = field(max_length=50)
        members: annotation
        if default is not None:
            members = default

    domain.register(League)
    domain.register(Team)
    return Team


def register_projection(domain, annotation, default=None, **options):
    class Team(Projection, **options):
        team_id: str = auto(identifier=True)
        name: str = field(max_length=50)
        members: annotation
        if default is not None:
            members = default

    domain.register(Team)
    return Team


def optional(collection, **arguments):
    return collection[str] | None, field(default=None, **arguments)


on_each_element = pytest.mark.parametrize(
    ("register", "element"),
    [
        (register_aggregate, "Aggregate"),
        (register_entity, "Entity"),
        (register_projection, "Projection"),
    ],
)

on_each_collection = pytest.mark.parametrize("collection", [list, set])


def advice(collection, *, in_index: bool = False) -> str:
    """Return the advice for ``Team``. A set has no fixed parts to name."""
    parts = (
        "When the value has a fixed number of parts, hold them in a value object "
        "with required fields, and declare the value object field on `Team` itself "
        f"with `unique=True`{', or name its attributes in the index' * in_index}. "
    )
    return (parts if collection is list else "") + (
        "To refuse a repeated member, store one record per member with a composite "
        'unique index, such as `Index("team_id", "user_id", unique=True)`.'
    )


def refusal(domain) -> str:
    with pytest.raises(IncorrectUsageError) as exc:
        domain.init(traverse=False)
    return str(exc.value)


class TestARefusedField:
    @on_each_element
    @on_each_collection
    def test_an_annotated_collection(self, test_domain, register, element, collection):
        register(test_domain, *optional(collection, unique=True))

        assert refusal(test_domain) == (
            f"{element} `Team` declares the {collection.__name__} field `members` "
            "with `unique=True`. MySQL, MariaDB and SQL Server cannot index the "
            f"column that Protean creates for a {collection.__name__}. "
            f"{advice(collection)}"
        )

    @on_each_element
    def test_a_list_field_spec(self, test_domain, register, element):
        register(test_domain, FieldSpec(list[str], default=list, unique=True))

        assert f"{element} `Team` declares the list field `members`" in refusal(
            test_domain
        )

    def test_a_list_with_no_item_type(self, test_domain):
        register_aggregate(
            test_domain, list[Any], field(default_factory=list, unique=True)
        )

        assert "declares the list field `members`" in refusal(test_domain)

    @on_each_element
    def test_an_annotated_list_of_value_objects(self, test_domain, register, element):
        test_domain.register(Seat)
        register(test_domain, list[Seat], field(default_factory=list, unique=True))

        assert f"{element} `Team` declares the list field `members`" in refusal(
            test_domain
        )

    @pytest.mark.parametrize("identifier", [False, True])
    def test_a_value_object_list(self, test_domain, identifier):
        class Team(Aggregate, auto_add_id_field=not identifier):
            seats = ValueObjectList(
                content_type=str, unique=True, identifier=identifier
            )

        test_domain.register(Team)

        assert "Aggregate `Team` declares the list field `seats`" in refusal(
            test_domain
        )

    def test_a_class_whose_serializer_returns_a_list(self, test_domain):
        class Team(Aggregate):
            route: Route = field(
                converter=read_route, serializer=write_route, unique=True
            )

        test_domain.register(Team)

        assert "declares the list field `route`" in refusal(test_domain)

    def test_a_cache_backed_projection(self, test_domain):
        register_projection(test_domain, *optional(list, unique=True), cache="default")

        assert "Projection `Team` declares the list field `members`" in refusal(
            test_domain
        )

    def test_a_field_inherited_from_an_abstract_aggregate(self, test_domain):
        class Group(Aggregate, abstract=True):
            members: set[str] | None = field(default=None, unique=True)

        class Team(Group):
            name: str = field(max_length=50)

        test_domain.register(Team)

        assert "Aggregate `Team` declares the set field `members`" in refusal(
            test_domain
        )

    @on_each_collection
    def test_domain_check_reports_the_error(self, test_domain, collection):
        register_aggregate(test_domain, *optional(collection, unique=True))

        report = test_domain.check(traverse=False)

        assert report["status"] == "fail"
        reported = f"{collection.__name__} field `members`"
        assert [reported in str(e) for e in report["errors"]] == [True]


class TestARefusedIndex:
    @on_each_element
    @on_each_collection
    def test_a_unique_index_over_a_collection(
        self, test_domain, register, element, collection
    ):
        register(
            test_domain, *optional(collection), indexes=[Index("members", unique=True)]
        )

        assert refusal(test_domain) == (
            f"Index `Index('members')` on {element} `Team` sets `unique=True` and "
            f"names `members`, a {collection.__name__} field. MySQL, MariaDB and SQL "
            "Server cannot index the column that Protean creates for a "
            f"{collection.__name__}. {advice(collection, in_index=True)}"
        )

    @pytest.mark.parametrize(
        "index",
        [
            Index("name", "members", unique=True),
            Index("members", unique=True, where=Q(name="Red")),
        ],
        ids=["composite", "partial"],
    )
    def test_a_composite_or_partial_index(self, test_domain, index):
        register_aggregate(test_domain, *optional(list), indexes=[index])

        assert "names `members`, a list field" in refusal(test_domain)

    def test_a_value_object_list(self, test_domain):
        class Team(Aggregate, indexes=[Index("seats", unique=True)]):
            seats = ValueObjectList(content_type=str)

        test_domain.register(Team)

        assert "names `seats`, a list field" in refusal(test_domain)

    @on_each_collection
    def test_a_collection_inside_a_value_object(self, test_domain, collection):
        class Info(ValueObject):
            tags: collection[str]

        class Team(Aggregate, indexes=[Index("info__tags", unique=True)]):
            info: Info

        test_domain.register(Info)
        test_domain.register(Team)

        assert (
            "names `info__tags`, which stores the value object field `Info.tags`, "
            f"a {collection.__name__} field."
        ) in refusal(test_domain)

    @on_each_collection
    @pytest.mark.parametrize("levels", [1, 2])
    def test_a_collection_inside_a_nested_value_object(
        self, test_domain, collection, levels
    ):
        class Geo(ValueObject):
            code: str = field(max_length=5)
            tags: collection[str]

        class Berth(ValueObject):
            geo: Geo

        nested = Geo if levels == 1 else Berth

        class Ship(ValueObject):
            place: nested

        class Team(Aggregate, indexes=[Index("ship__place", unique=True)]):
            ship: Ship

        for element in (Geo, Berth, Ship, Team):
            test_domain.register(element)

        kind = collection.__name__
        assert refusal(test_domain) == (
            "Index `Index('ship__place')` on Aggregate `Team` sets `unique=True` and "
            "names `ship__place`, which stores the value object field `Ship.place`, a "
            f"value object that holds the {kind} field `Geo.tags`. The column that "
            "Protean creates for a nested value object cannot enforce uniqueness by "
            f"the value of a {kind} inside it on any SQL database. "
            f"{advice(collection, in_index=True)}"
        )

    @on_each_collection
    def test_a_plain_index_on_a_nested_value_object_is_accepted(
        self, test_domain, collection
    ):
        class Geo(ValueObject):
            tags: collection[str]

        class Ship(ValueObject):
            place: Geo

        class Team(Aggregate, indexes=[Index("ship__place")]):
            ship: Ship

        for element in (Geo, Ship, Team):
            test_domain.register(element)

        assert test_domain.check(traverse=False)["errors"] == []


def register_inheriting(domain, annotation, **options):
    """Register a ``Team`` that inherits ``members`` from a Pydantic model outside Protean."""

    class Roster(BaseModel):
        members: annotation

    class Team(Roster, Aggregate, **options):
        name: str = field(max_length=50)

    domain.register(Team)
    return Team


class TestAFieldInheritedFromAPydanticModel:
    """Pydantic keeps a ``type`` statement and inner ``Annotated`` metadata on such a field."""

    @pytest.mark.parametrize(
        ("annotation", "kind"),
        [
            (list[str], "list"),
            (Members, "list"),
            (Badges, "set"),
            (Scores, "dict"),
            (Squad, "list"),
            (Members | None, "list"),
            (Annotated[Badges, Field(max_length=3)], "set"),
            (Annotated[list[str], Field(max_length=3)] | None, "list"),
            (Nested, "list"),
            (Several[str], "list"),
            (Same[set[str]], "set"),
            (Possibly[Possibly[list[str]]], "list"),
        ],
        ids=str,
    )
    def test_a_unique_index_is_refused(self, test_domain, annotation, kind):
        register_inheriting(
            test_domain, annotation, indexes=[Index("members", unique=True)]
        )

        assert f"names `members`, a {kind} field" in refusal(test_domain)

    @pytest.mark.parametrize("annotation", [Label, Possibly[str]], ids=str)
    def test_a_unique_index_over_another_type_is_accepted(
        self, test_domain, annotation
    ):
        register_inheriting(
            test_domain, annotation, indexes=[Index("members", unique=True)]
        )

        assert test_domain.check(traverse=False)["errors"] == []

    def test_init_leaves_a_type_statement_that_does_not_evaluate(self, test_domain):
        Team = register_inheriting(
            test_domain, Unresolved, indexes=[Index("members", unique=True)]
        )

        test_domain.init(traverse=False)

        assert stored_type_members(declared_fields(Team)["members"]) == [Unresolved]

    def test_a_plain_index_is_accepted(self, test_domain):
        register_inheriting(test_domain, Members, indexes=[Index("members")])

        assert test_domain.check(traverse=False)["errors"] == []


@pytest.fixture(params=["memory", pytest.param("sqlite", marks=pytest.mark.sqlite)])
def stored_domain(request):
    """Yield a domain on the memory database, then one on SQLite."""
    domain = Domain(name="Teams")
    if request.param == "sqlite":
        domain.config["databases"]["default"] = {
            "provider": "sqlite",
            "database_uri": "sqlite:///:memory:",
        }
    yield domain
    domain.close()


@pytest.mark.no_test_domain
class TestAnAcceptedCollection:
    @on_each_collection
    @pytest.mark.parametrize(
        "indexes",
        [
            [],
            [Index("members")],
            [Index("name", unique=True, include=("members",))],
        ],
        ids=["no index", "plain index", "included in a unique index"],
    )
    def test_it_saves_and_reads_back(self, stored_domain, collection, indexes):
        Team = register_aggregate(stored_domain, *optional(collection), indexes=indexes)
        stored_domain.init(traverse=False)

        with stored_domain.domain_context():
            stored_domain.setup_database()
            repo = stored_domain.repository_for(Team)
            team = Team(name="Red", members=collection(["ana"]))
            repo.add(team)

            assert repo.get(team.id).members == collection(["ana"])

    def test_a_unique_value_object_in_place_of_the_list(self, stored_domain):
        class Span(ValueObject):
            low: int
            high: int

        class Shift(Aggregate):
            span: Span = field(unique=True)

        stored_domain.register(Span)
        stored_domain.register(Shift)
        stored_domain.init(traverse=False)

        with stored_domain.domain_context():
            stored_domain.setup_database()
            repo = stored_domain.repository_for(Shift)
            repo.add(Shift(span=Span(low=9, high=12)))
            repo.add(Shift(span=Span(low=9, high=17)))
            with pytest.raises(ValidationError):
                repo.add(Shift(span=Span(low=9, high=12)))

            assert repo.query.all().total == 2


class TestAFieldOutsideTheRule:
    def test_a_list_identifier(self, test_domain):
        class Team(Aggregate):
            members: FieldSpec(list[str], default=list, identifier=True)

        test_domain.register(Team)

        assert test_domain.check(traverse=False)["errors"] == []

    def test_a_value_object_list_identifier(self, test_domain):
        class Team(Aggregate, auto_add_id_field=False):
            seats = ValueObjectList(content_type=str, identifier=True)

        test_domain.register(Team)

        assert test_domain.check(traverse=False)["errors"] == []

    def test_a_value_object_list_that_sets_no_field_options(self, test_domain):
        class Seats(ValueObjectList):
            def __init__(self) -> None:
                self.content_type = str
                self.pickled = False
                self.identifier = self.unique = self.required = False
                self.default = self.deprecated = self.description = None
                self.renamed_from = self.choices = None
                self._validators = []
                self.error_messages = {}

        class Team(Aggregate):
            seats = Seats()

        test_domain.register(Team)

        assert test_domain.check(traverse=False)["errors"] == []

    def test_a_unique_list_on_an_abstract_aggregate_alone(self, test_domain):
        class Group(Aggregate, abstract=True):
            members: list[str] | None = field(default=None, unique=True)

        test_domain.init(traverse=False)

        assert Group.meta_.abstract
        assert test_domain.check(traverse=False)["errors"] == []


class TestAnEventSourcedElement:
    def test_a_unique_index_raises_the_event_sourcing_error(self, test_domain):
        register_aggregate(
            test_domain,
            *optional(list),
            event_sourced=True,
            indexes=[Index("members", unique=True)],
        )

        assert "keeps one stream per aggregate" in refusal(test_domain)

    @pytest.mark.parametrize("declared", ["index", "field"])
    def test_domain_check_reports_only_the_event_sourcing_error(
        self, test_domain, declared
    ):
        class League(Aggregate, event_sourced=True):
            teams: list["Team"] = field(default_factory=list)

        indexes = [Index("members", unique=True)] if declared == "index" else []

        class Team(Entity, part_of=League, indexes=indexes):
            members: list[str] | None = field(default=None, unique=declared == "field")

        test_domain.register(League)
        test_domain.register(Team)

        errors = [str(e) for e in test_domain.check(traverse=False)["errors"]]

        assert len(errors) == 1
        assert "belongs to the event-sourced aggregate `League`" in errors[0]

    def test_a_unique_list_identifier_is_refused(self, test_domain):
        class Team(Aggregate, event_sourced=True):
            members: FieldSpec(list[str], default=list, identifier=True, unique=True)

        test_domain.register(Team)

        assert refusal(test_domain) == (
            "Aggregate `Team` declares the list field `members` with `unique=True`. "
            "An identifier is unique without it, so remove `unique=True`."
        )

    def test_a_list_identifier_is_accepted(self, test_domain):
        class Team(Aggregate, event_sourced=True):
            members: FieldSpec(list[str], default=list, identifier=True)

        test_domain.register(Team)

        assert test_domain.check(traverse=False)["errors"] == []


@pytest.mark.parametrize(
    ("indexes", "expected"),
    [
        (Index("members", unique=True), "must be a list of Index"),
        (["members"], "must contain Index instances"),
        ([Index("captains", unique=True)], "captains"),
    ],
    ids=["bare index", "string entry", "unknown name"],
)
def test_domain_check_reports_a_malformed_indexes_option_once(
    test_domain, indexes, expected
):
    register_aggregate(test_domain, *optional(list), indexes=indexes)

    errors = [str(e) for e in test_domain.check(traverse=False)["errors"]]

    assert len(errors) == 1
    assert expected in errors[0]
