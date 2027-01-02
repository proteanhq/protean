import pytest

from protean import Aggregate, F, ValueObject
from protean.fields import field
from protean.port.database import DatabaseCapabilities
from protean.utils.query import Q


class Pet(Aggregate):
    kind: str | None = field(max_length=20, default=None)
    name: str | None = field(max_length=20, default=None)


class Address(ValueObject):
    city: str = field(max_length=20)


class Person(Aggregate):
    name: str = field(max_length=20)
    country: str | None = field(max_length=20, default=None)
    home: str | None = field(max_length=20, default=None)
    age: int | None = None
    address: Address | None = None
    settings: dict[str, int] | None = None
    defaults: dict[str, int] | None = None


class Limits(ValueObject):
    sizes: dict[str, int]


class Plan(Aggregate):
    name: str = field(max_length=20)
    sizes: dict[str, int]
    limits: Limits | None = None
    ceilings: Limits | None = None


class Note(Aggregate):
    name: str = field(max_length=20)
    tags: list[str | None] | None = None
    marks: list[str | None] = field(default_factory=list)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (Pet, Address, Person, Limits, Plan, Note):
        test_domain.register(element)
    test_domain.init(traverse=False)


def _provider(test_domain):
    return test_domain.config["databases"]["default"]["provider"]


def _create(test_domain, **values):
    return test_domain.repository_for(Pet)._dao.create(**values).id


def _ids(test_domain, *args, exclude=False, **kwargs):
    query = test_domain.repository_for(Pet)._dao.query.limit(None)
    results = (
        query.exclude(*args, **kwargs) if exclude else query.filter(*args, **kwargs)
    )
    return {pet.id for pet in results.all().items}


@pytest.fixture
def kinds(test_domain, db):
    return {
        "cat": _create(test_domain, kind="cat"),
        "dog": _create(test_domain, kind="dog"),
        "fish": _create(test_domain, kind="fish"),
        "none": _create(test_domain, name="Nameless"),
    }


@pytest.fixture
def pets(test_domain, db):
    return {
        "dog_rex": _create(test_domain, kind="dog", name="Rex"),
        "dog_max": _create(test_domain, kind="dog", name="Max"),
        "cat_rex": _create(test_domain, kind="cat", name="Rex"),
    }


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestNegatedOr:
    def test_negated_or_matches_the_and_of_negations(self, test_domain, kinds):
        negated_or = _ids(test_domain, ~(Q(kind="dog") | Q(kind="fish")))
        and_of_negations = _ids(test_domain, ~Q(kind="dog") & ~Q(kind="fish"))

        assert kinds["cat"] in negated_or
        assert negated_or == and_of_negations

    def test_negated_or_keeps_a_record_with_an_unset_field(self, test_domain, kinds):
        assert _ids(test_domain, ~(Q(kind="dog") | Q(kind="fish"))) == {
            kinds["cat"],
            kinds["none"],
        }


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestNegatedAnd:
    def test_negated_and_excludes_only_records_matching_both(self, test_domain, pets):
        assert _ids(test_domain, ~(Q(kind="dog") & Q(name="Rex"))) == {
            pets["dog_max"],
            pets["cat_rex"],
        }

    def test_negated_multi_keyword_q_means_not_both(self, test_domain, pets):
        assert _ids(test_domain, ~Q(kind="dog", name="Rex")) == {
            pets["dog_max"],
            pets["cat_rex"],
        }

    def test_exclude_with_two_keywords_drops_a_record_matching_either(
        self, test_domain, pets
    ):
        assert _ids(test_domain, exclude=True, kind="dog", name="Rex") == set()

    def test_exclude_with_one_keyword(self, test_domain, pets):
        assert _ids(test_domain, exclude=True, kind="dog") == {pets["cat_rex"]}

    def test_negated_and_with_an_unset_field(self, test_domain, pets):
        nameless_cat = _create(test_domain, kind="cat")

        assert nameless_cat in _ids(test_domain, ~(Q(kind="dog") & Q(name="Rex")))
        # ``name = "Rex"`` is false for the unset name.
        assert _ids(test_domain, ~(Q(kind="cat") & Q(name="Rex"))) == {
            pets["dog_rex"],
            pets["dog_max"],
            nameless_cat,
        }


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestNestedNegation:
    def test_double_negation(self, test_domain, pets):
        assert _ids(test_domain, ~~Q(kind="dog")) == {
            pets["dog_rex"],
            pets["dog_max"],
        }

    def test_triple_negation_of_an_or(self, test_domain, pets):
        assert _ids(test_domain, ~~~(Q(kind="cat") | Q(name="Max"))) == {
            pets["dog_rex"]
        }

    def test_negated_or_containing_an_and(self, test_domain, pets):
        expression = ~(Q(kind="dog") | (Q(kind="cat") & Q(name="Rex")))
        assert _ids(test_domain, expression) == set()

    def test_negated_or_containing_a_partial_and(self, test_domain, pets):
        expression = ~(Q(name="Max") | (Q(kind="cat") & Q(name="Rex")))
        assert _ids(test_domain, expression) == {pets["dog_rex"]}

    def test_negated_and_under_an_or(self, test_domain, pets):
        expression = Q(kind="cat") | ~(Q(kind="dog") & Q(name="Rex"))
        assert _ids(test_domain, expression) == {pets["dog_max"], pets["cat_rex"]}

    def test_negated_or_containing_a_negated_or(self, test_domain, pets):
        # NOT (NOT (dog OR Max) OR Rex) == (dog OR Max) AND NOT Rex
        expression = ~(~(Q(kind="dog") | Q(name="Max")) | Q(name="Rex"))
        assert _ids(test_domain, expression) == {pets["dog_max"]}

    def test_exclude_with_a_negated_or(self, test_domain, pets):
        # exclude(NOT (cat OR Max)) keeps the records matching cat OR Max.
        assert _ids(test_domain, ~(Q(kind="cat") | Q(name="Max")), exclude=True) == {
            pets["cat_rex"],
            pets["dog_max"],
        }


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestExcludeWithAPositionalQ:
    def test_exclude_with_an_or(self, test_domain, pets):
        assert _ids(test_domain, Q(kind="cat") | Q(name="Max"), exclude=True) == {
            pets["dog_rex"]
        }

    def test_exclude_with_a_single_condition_q(self, test_domain, pets):
        assert _ids(test_domain, Q(kind="dog"), exclude=True) == {pets["cat_rex"]}

    def test_exclude_with_a_multi_keyword_q_drops_records_matching_both(
        self, test_domain, pets
    ):
        assert _ids(test_domain, Q(kind="dog", name="Rex"), exclude=True) == {
            pets["dog_max"],
            pets["cat_rex"],
        }

    def test_exclude_negates_each_positional_q_on_its_own(self, test_domain, pets):
        assert _ids(test_domain, Q(kind="dog"), Q(name="Rex"), exclude=True) == set()

    def test_exclude_with_a_q_and_a_keyword(self, test_domain, pets):
        # NOT (cat OR fish) AND NOT Rex
        expression = Q(kind="cat") | Q(kind="fish")
        assert _ids(test_domain, expression, exclude=True, name="Rex") == {
            pets["dog_max"]
        }


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestEmptyQ:
    def test_negated_empty_q_filters_nothing(self, test_domain, pets):
        assert _ids(test_domain, ~Q()) == set(pets.values())

    def test_negated_empty_q_keeps_the_condition_it_is_combined_with(
        self, test_domain, pets
    ):
        assert _ids(test_domain, ~Q() & Q(kind="dog")) == {
            pets["dog_rex"],
            pets["dog_max"],
        }

    def test_exclude_with_an_empty_q_drops_nothing(self, test_domain, pets):
        assert _ids(test_domain, Q(), exclude=True) == set(pets.values())

    def test_exclude_with_an_empty_q_and_a_keyword(self, test_domain, pets):
        assert _ids(test_domain, Q(), exclude=True, kind="dog") == {pets["cat_rex"]}

    def test_double_negated_empty_q_filters_nothing(self, test_domain, pets):
        assert _ids(test_domain, ~~Q()) == set(pets.values())

    def test_double_negated_empty_q_keeps_the_condition_it_is_combined_with(
        self, test_domain, pets
    ):
        assert _ids(test_domain, ~~Q() & Q(kind="dog")) == {
            pets["dog_rex"],
            pets["dog_max"],
        }


def _query(test_domain, aggregate_cls=Person):
    return test_domain.repository_for(aggregate_cls)._dao.query


def _names(query):
    return {item.name for item in query.all().items}


def _add(test_domain, *items):
    for item in items:
        test_domain.repository_for(type(item)).add(item)


@pytest.fixture
def people(test_domain, db):
    _add(
        test_domain,
        Person(name="Ann", country="US", age=30),
        Person(name="Bob", country="CA", age=15),
        Person(name="Cy"),
    )


US, ADULT = Q(country="US"), Q(age__gte=18)


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
@pytest.mark.usefixtures("people")
class TestAnUnsetField:
    @pytest.mark.parametrize(
        "criteria", [US, Q(country__in=["US"]), ADULT, Q(country__contains="US")]
    )
    def test_a_negated_comparison_keeps_the_record(self, test_domain, criteria):
        query = _query(test_domain)

        assert _names(query.filter(criteria)) == {"Ann"}
        assert _names(query.exclude(criteria)) == {"Bob", "Cy"}
        assert _names(query.filter(~criteria)) == {"Bob", "Cy"}
        assert _names(query.filter(~~criteria)) == {"Ann"}

    def test_exclude_by_keyword_keeps_the_record(self, test_domain):
        query = _query(test_domain)

        assert _names(query.exclude(country="US")) == {"Bob", "Cy"}
        assert _names(query.exclude(country__in=["US"])) == {"Bob", "Cy"}
        assert _names(query.exclude(age__gte=18)) == {"Bob", "Cy"}

    @pytest.mark.parametrize(
        ("criteria", "expected"),
        [
            (~(US | ADULT), {"Bob", "Cy"}),
            (~Q(country="US", age__gte=18), {"Bob", "Cy"}),
            (~(US | (Q(country="CA") & Q(age__lt=18))), {"Cy"}),
            (~(US & ~ADULT), {"Ann", "Bob", "Cy"}),
            (~(~US & Q(name="Cy")), {"Ann", "Bob"}),
        ],
    )
    def test_the_rule_holds_at_every_depth(self, test_domain, criteria, expected):
        assert _names(_query(test_domain).filter(criteria)) == expected

    def test_isnull_is_unchanged(self, test_domain):
        query = _query(test_domain)

        assert _names(query.exclude(country__isnull=True)) == {"Ann", "Bob"}
        assert _names(query.exclude(country__isnull=False)) == {"Cy"}

    def test_isnull_false_leaves_out_the_record(self, test_domain):
        query = _query(test_domain).exclude(country="US")

        assert _names(query.filter(country__isnull=False)) == {"Bob"}

    def test_none_as_the_filter_value(self, test_domain):
        if _provider(test_domain) == "elasticsearch":
            pytest.skip("Elasticsearch has no comparison with `None`")
        query = _query(test_domain)

        assert _names(query.exclude(country=None)) == {"Ann", "Bob"}
        nested = ~(Q(country=None) | Q(name="Ann"))
        assert _names(query.filter(nested)) == {"Bob"}

    def test_none_in_a_list_matches_no_record(self, test_domain):
        if _provider(test_domain) == "elasticsearch":
            pytest.skip("Elasticsearch has no comparison with `None`")
        query = _query(test_domain)

        assert _names(query.filter(country__in=["US", None])) == {"Ann"}
        assert _names(query.exclude(country__in=["US", None])) == {"Bob", "Cy"}
        assert _names(query.exclude(country__in=[None])) == {"Ann", "Bob", "Cy"}

    def test_excluding_an_empty_list_drops_no_record(self, test_domain):
        query = _query(test_domain)

        assert _names(query.exclude(country__in=[])) == {"Ann", "Bob", "Cy"}

    def test_an_unset_value_object(self, test_domain):
        _add(
            test_domain,
            Person(name="Dee", address=Address(city="Paris")),
            Person(name="Eve", address=Address(city="Rome")),
        )

        assert _names(_query(test_domain).exclude(address__city="Paris")) == {
            "Ann",
            "Bob",
            "Cy",
            "Eve",
        }


@pytest.mark.requires(
    DatabaseCapabilities.CRUD,
    DatabaseCapabilities.FILTER,
    DatabaseCapabilities.BULK_OPERATIONS,
)
@pytest.mark.usefixtures("people")
class TestABulkWrite:
    def test_update_changes_the_records_the_query_returns(self, test_domain):
        query = _query(test_domain)

        assert query.exclude(country="US").update(home="Oslo") == 2
        assert _names(query.filter(home="Oslo")) == {"Bob", "Cy"}

    def test_delete_removes_the_records_the_query_returns(self, test_domain):
        query = _query(test_domain)

        assert query.exclude(country="US").delete() == 2
        assert _names(query) == {"Ann"}


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
@pytest.mark.usefixtures("db")
class TestAnUnsetFieldReference:
    @pytest.fixture(autouse=True)
    def compares_fields(self, test_domain):
        if _provider(test_domain) == "elasticsearch":
            pytest.skip("Elasticsearch has no field-to-field comparison")

    def test_either_side_unset_keeps_the_record(self, test_domain):
        _add(
            test_domain,
            Person(name="same", country="US", home="US"),
            Person(name="other", country="US", home="CA"),
            Person(name="left", home="US"),
            Person(name="right", country="US"),
            Person(name="both"),
        )
        query = _query(test_domain)

        assert _names(query.filter(country=F("home"))) == {"same"}
        assert _names(query.exclude(country=F("home"))) == {
            "other",
            "left",
            "right",
            "both",
        }

    def test_two_dict_fields(self, test_domain):
        if _provider(test_domain) == "postgresql":
            pytest.skip("PostgreSQL has no equality operator for `JSON`")
        _add(
            test_domain,
            Person(name="same", settings={"k": 1}, defaults={"k": 1}),
            Person(name="other", settings={"k": 1}, defaults={"k": 2}),
            Person(name="left", defaults={"k": 1}),
            Person(name="right", settings={"k": 1}),
            Person(name="both"),
        )

        query = _query(test_domain)
        # These databases store both ``None`` values as JSON ``null``, which is
        # equal to itself.
        stores_json_null = _provider(test_domain) in ("sqlite", "mysql", "mariadb")

        assert _names(query.filter(settings=F("defaults"))) == (
            {"same", "both"} if stores_json_null else {"same"}
        )
        assert _names(query.exclude(settings=F("defaults"))) == {
            "other",
            "left",
            "right",
            "both",
        }

    def test_a_required_dict_of_an_unset_value_object(self, test_domain):
        if _provider(test_domain) == "postgresql":
            pytest.skip("PostgreSQL has no equality operator for `JSON`")
        _add(
            test_domain,
            Plan(
                name="same",
                sizes={"k": 1},
                limits=Limits(sizes={"k": 1}),
                ceilings=Limits(sizes={"k": 1}),
            ),
            Plan(name="unset", sizes={"k": 1}),
        )

        query = _query(test_domain, Plan)
        assert _names(query.exclude(limits__sizes=F("sizes"))) == {"unset"}
        both_unset = query.exclude(limits__sizes=F("ceilings__sizes"))
        assert _names(both_unset) == {"unset"}


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
@pytest.mark.usefixtures("db")
class TestACollectionThatHoldsNone:
    def test_an_unset_dict(self, test_domain):
        if _provider(test_domain) in ("postgresql", "elasticsearch"):
            pytest.skip("The adapter does not compare a whole `dict`")
        _add(
            test_domain,
            Person(name="one", settings={"k": 1}),
            Person(name="two", settings={"k": 2}),
            Person(name="none"),
        )
        query = _query(test_domain)

        assert _names(query.filter(settings={"k": 1})) == {"one"}
        assert _names(query.exclude(settings={"k": 1})) == {"two", "none"}

    def test_any_on_a_list_that_holds_none(self, test_domain):
        if _provider(test_domain) not in ("memory", "postgresql"):
            pytest.skip("The adapter does not filter a list with `None` by item")
        _add(
            test_domain,
            Note(name="x", tags=["x"], marks=["x"]),
            Note(name="a_none", tags=["a", None], marks=["a", None]),
            Note(name="unset"),
        )
        query = _query(test_domain, Note)

        assert _names(query.filter(tags__any="x")) == {"x"}
        assert _names(query.exclude(tags__any="x")) == {"a_none", "unset"}
        assert _names(query.exclude(marks__any="x")) == {"a_none", "unset"}
