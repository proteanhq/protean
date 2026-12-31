from datetime import datetime, timedelta

import pytest

from protean import Aggregate, F, ValueObject
from protean.core.queryset import QuerySet
from protean.exceptions import TooManyObjectsError
from protean.fields import field
from protean.port.database import DatabaseCapabilities
from protean.utils.query import Q
from tests.support.stored_names import register_renamed


class Person(Aggregate):
    first_name: str = field(max_length=50)
    last_name: str = field(max_length=50)
    age: int = 21
    created_at: datetime = field(default_factory=datetime.now)


class Address(ValueObject):
    street: str | None = field(max_length=50, default=None)
    city: str | None = field(max_length=50, default=None)


class Shipment(Aggregate):
    code: str | None = field(max_length=50, default=None)
    to: Address | None = None


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Person)
    register_renamed(test_domain, Shipment, {"code": "shipment_code"})


@pytest.mark.requires(
    DatabaseCapabilities.CRUD,
    DatabaseCapabilities.FILTER,
    DatabaseCapabilities.ORDERING,
)
class TestDAOFilterFunctionality:
    def test_filtering_of_database_records(self, test_domain):
        test_domain.repository_for(Person)._dao.create(
            first_name="John", last_name="Doe", age=22
        )
        test_domain.repository_for(Person)._dao.create(
            first_name="Jane", last_name="Doe", age=18
        )
        test_domain.repository_for(Person)._dao.create(
            first_name="Baby", last_name="Roe", age=2
        )

        people = test_domain.repository_for(Person)._dao.query.filter(last_name="Doe")
        assert people is not None
        assert people.total == 2
        assert len(people.items) == 2

    def test_traversal_of_filter_results(self, test_domain):
        for counter in range(1, 5):
            test_domain.repository_for(Person)._dao.create(
                id=str(counter), first_name=f"John{counter}", last_name="Doe"
            )

        people = (
            test_domain.repository_for(Person)._dao.query.limit(2).order_by("id").all()
        )
        assert people is not None
        assert people.total == 4
        assert len(people.items) == 2
        assert people.first.id == "1"
        assert people.has_next
        assert not people.has_prev

        people = (
            test_domain.repository_for(Person)
            ._dao.query.offset(2)
            .limit(2)
            .order_by("id")
            .all()
        )
        assert len(people.items) == 2
        assert people.first.id == "3"
        assert not people.has_next
        assert people.has_prev

    def test_entity_query_initialization(self, test_domain):
        dao = test_domain.repository_for(Person)._dao
        query = dao.query

        assert query is not None
        assert isinstance(query, QuerySet)
        assert query._criteria == QuerySet(dao, test_domain, Person)._criteria

    def test_filter_initialization_of_query_from_entity(self, test_domain):
        filters = [
            test_domain.repository_for(Person)._dao.query.filter(first_name="Murdock"),
            test_domain.repository_for(Person)
            ._dao.query.filter(first_name="Jean")
            .filter(last_name="John"),
            test_domain.repository_for(Person)._dao.query.offset(1),
            test_domain.repository_for(Person)._dao.query.limit(25),
            test_domain.repository_for(Person)._dao.query.order_by("first_name"),
            test_domain.repository_for(Person)._dao.query.exclude(first_name="Bravo"),
        ]

        for filter in filters:
            assert isinstance(filter, QuerySet)

    def test_that_chaining_filters_returns_a_queryset_for_further_chaining(
        self, test_domain
    ):
        person_query = test_domain.repository_for(Person)._dao.query.filter(
            first_name="Murdock"
        )
        filters = [
            person_query,
            test_domain.repository_for(Person)
            ._dao.query.filter(first_name="Jean")
            .filter(last_name="John"),
            person_query.offset(5 * 5),
            person_query.limit(5),
            person_query.order_by("first_name"),
            person_query.exclude(last_name="Murdock"),
        ]

        for filter in filters:
            assert isinstance(filter, QuerySet)

    def test_filter_by_chaining_example_1(self, test_domain):
        test_domain.repository_for(Person)._dao.create(
            id="2", first_name="Murdock", age=7, last_name="John"
        )
        test_domain.repository_for(Person)._dao.create(
            id="3", first_name="Jean", age=3, last_name="John"
        )
        test_domain.repository_for(Person)._dao.create(
            id="4", first_name="Bart", age=6, last_name="Carrie"
        )

        query = (
            test_domain.repository_for(Person)
            ._dao.query.filter(first_name="Jean")
            .filter(last_name="John")
            .filter(age=3)
        )
        people = query.all()

        assert people is not None
        assert people.total == 1
        assert len(people.items) == 1

        person = people.first
        assert person.id == "3"

    def test_filter_by_chaining_example_2(self, test_domain):
        test_domain.repository_for(Person)._dao.create(
            id="2", first_name="Murdock", age=7, last_name="John"
        )
        test_domain.repository_for(Person)._dao.create(
            id="3", first_name="Jean", age=3, last_name="John"
        )
        test_domain.repository_for(Person)._dao.create(
            id="4", first_name="Bart", age=6, last_name="Carrie"
        )

        query = test_domain.repository_for(Person)._dao.query.filter(last_name="John")
        people = query.all()

        assert people is not None
        assert people.total == 2
        assert len(people.items) == 2

        person = people.first
        assert person.id == "2"

    def test_filter_by_chaining_example_3(self, test_domain):
        test_domain.repository_for(Person)._dao.create(
            id="2", first_name="Murdock", age=7, last_name="John"
        )
        test_domain.repository_for(Person)._dao.create(
            id="3", first_name="Jean", age=3, last_name="John"
        )
        test_domain.repository_for(Person)._dao.create(
            id="4", first_name="Bart", age=6, last_name="Carrie"
        )

        query = (
            test_domain.repository_for(Person)
            ._dao.query.filter(last_name="John")
            .order_by("age")
        )
        people = query.all()

        assert people is not None
        assert people.total == 2
        assert len(people.items) == 2

        person = people.first
        assert person.id == "3"

    def test_results_retrieved_with_filter(self, test_domain):
        test_domain.repository_for(Person)._dao.create(
            id="2", first_name="Murdock", age=7, last_name="John"
        )
        test_domain.repository_for(Person)._dao.create(
            id="3", first_name="Jean", age=3, last_name="John"
        )
        test_domain.repository_for(Person)._dao.create(
            id="4", first_name="Bart", age=6, last_name="Carrie"
        )

        people = test_domain.repository_for(Person)._dao.query.filter(last_name="John")
        assert people is not None
        assert people.total == 2
        assert len(people.items) == 2

        people = (
            test_domain.repository_for(Person)
            ._dao.query.filter(last_name="John")
            .order_by("-age")
        )
        assert people is not None
        assert people.first.age == 7
        assert people.first.first_name == "Murdock"

    def test_results_retrieved_after_exclusion(self, test_domain):
        test_domain.repository_for(Person)._dao.create(
            id="2", first_name="Murdock", age=7, last_name="John"
        )
        test_domain.repository_for(Person)._dao.create(
            id="3", first_name="Jean", age=3, last_name="John"
        )
        test_domain.repository_for(Person)._dao.create(
            id="4", first_name="Bart", age=6, last_name="Carrie"
        )

        people = test_domain.repository_for(Person)._dao.query.exclude(last_name="John")
        assert people is not None
        assert people.total == 1
        assert len(people.items) == 1
        assert people.first.age == 6
        assert people.first.first_name == "Bart"

    def test_results_retrieved_after_multiple_value_exclusion(self, test_domain):
        test_domain.repository_for(Person)._dao.create(
            id="2", first_name="Murdock", age=7, last_name="John"
        )
        test_domain.repository_for(Person)._dao.create(
            id="3", first_name="Jean", age=3, last_name="John"
        )
        test_domain.repository_for(Person)._dao.create(
            id="4", first_name="Bart", age=6, last_name="Carrie"
        )

        people = test_domain.repository_for(Person)._dao.query.exclude(
            first_name__in=["Murdock", "Jean"]
        )
        assert people is not None
        assert people.total == 1
        assert len(people.items) == 1
        assert people.first.age == 6
        assert people.first.first_name == "Bart"

    def test_error_on_finding_multiple_results(self, test_domain):
        test_domain.repository_for(Person)._dao.create(
            id="2346", first_name="Johnny1", last_name="Bravo", age=8
        )
        test_domain.repository_for(Person)._dao.create(
            id="2347", first_name="Johnny1", last_name="Gravo", age=6
        )

        with pytest.raises(TooManyObjectsError):
            test_domain.repository_for(Person)._dao.find_by(first_name="Johnny1")


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestDAOLookups:
    def test_comparisons_using_different_operators(self, test_domain):
        test_domain.repository_for(Person)._dao.create(
            id="2", first_name="Murdock", age=7, last_name="John"
        )
        test_domain.repository_for(Person)._dao.create(
            id="3", first_name="Jean", age=3, last_name="john"
        )
        test_domain.repository_for(Person)._dao.create(
            id="4", first_name="Bart", age=6, last_name="Carrie"
        )

        people_gte = test_domain.repository_for(Person)._dao.query.filter(age__gte=3)
        people_datetime_gte = test_domain.repository_for(Person)._dao.query.filter(
            created_at__gte=datetime.now() - timedelta(hours=24)
        )
        people_lte = test_domain.repository_for(Person)._dao.query.filter(age__lte=6)
        people_gt = test_domain.repository_for(Person)._dao.query.filter(age__gt=3)
        people_lt = test_domain.repository_for(Person)._dao.query.filter(age__lt=6)
        people_in = test_domain.repository_for(Person)._dao.query.filter(
            first_name__in=["Jean", "Bart", "Nobody"]
        )
        people_exact = test_domain.repository_for(Person)._dao.query.filter(
            last_name__exact="John"
        )
        people_iexact = test_domain.repository_for(Person)._dao.query.filter(
            last_name__iexact="John"
        )

        assert people_gte.total == 3
        assert people_datetime_gte.total == 3
        assert people_lte.total == 2
        assert people_gt.total == 2
        assert people_lt.total == 1
        assert people_in.total == 2
        assert people_exact.total == 1
        assert people_iexact.total == 2

    def test_filtering_using_contains(self, test_domain):
        test_domain.repository_for(Person)._dao.create(
            id="2", first_name="Murdock", age=7, last_name="John"
        )
        test_domain.repository_for(Person)._dao.create(
            id="3", first_name="Jean", age=3, last_name="john"
        )
        test_domain.repository_for(Person)._dao.create(
            id="4", first_name="Bart", age=6, last_name="Carrie"
        )

        people_contains = test_domain.repository_for(Person)._dao.query.filter(
            last_name__contains="Joh"
        )
        people_icontains = test_domain.repository_for(Person)._dao.query.filter(
            last_name__icontains="Joh"
        )

        assert people_contains.total == 1
        assert people_icontains.total == 2
        assert (
            test_domain.repository_for(Person)
            ._dao.query.filter(last_name__icontains="joh")
            .total
            == 2
        )

    def test_filtering_using_startswith(self, test_domain):
        test_domain.repository_for(Person)._dao.create(
            id="2", first_name="Murdock", age=7, last_name="Johnson"
        )
        test_domain.repository_for(Person)._dao.create(
            id="3", first_name="Jean", age=3, last_name="Jones"
        )
        test_domain.repository_for(Person)._dao.create(
            id="4", first_name="Bart", age=6, last_name="Carrie"
        )

        people_startswith = test_domain.repository_for(Person)._dao.query.filter(
            last_name__startswith="Jo"
        )
        assert people_startswith.total == 2

        people_startswith_no_match = test_domain.repository_for(
            Person
        )._dao.query.filter(last_name__startswith="Zo")
        assert people_startswith_no_match.total == 0

    def test_filtering_using_endswith(self, test_domain):
        test_domain.repository_for(Person)._dao.create(
            id="2", first_name="Murdock", age=7, last_name="Johnson"
        )
        test_domain.repository_for(Person)._dao.create(
            id="3", first_name="Jean", age=3, last_name="Watson"
        )
        test_domain.repository_for(Person)._dao.create(
            id="4", first_name="Bart", age=6, last_name="Carrie"
        )

        people_endswith = test_domain.repository_for(Person)._dao.query.filter(
            last_name__endswith="son"
        )
        assert people_endswith.total == 2

        people_endswith_no_match = test_domain.repository_for(Person)._dao.query.filter(
            last_name__endswith="xyz"
        )
        assert people_endswith_no_match.total == 0

    def test_exception_on_usage_of_unsupported_comparison_operator(self, test_domain):
        test_domain.repository_for(Person)._dao.create(
            id="2", first_name="Murdock", age=7, last_name="John"
        )
        test_domain.repository_for(Person)._dao.create(
            id="3", first_name="Jean", age=3, last_name="John"
        )
        test_domain.repository_for(Person)._dao.create(
            id="4", first_name="Bart", age=6, last_name="Carrie"
        )

        with pytest.raises(NotImplementedError):
            test_domain.repository_for(Person)._dao.query.filter(age__notexact=3).all()

    def test_unknown_lookup_error_names_the_lookup_and_the_provider(self, test_domain):
        test_domain.repository_for(Person)._dao.create(
            id="2", first_name="Murdock", age=7, last_name="John"
        )
        provider = test_domain.databases["default"]

        with pytest.raises(NotImplementedError) as exc_info:
            test_domain.repository_for(Person)._dao.query.filter(
                first_name__nosuch="x"
            ).all()

        assert str(exc_info.value) == (
            f"Lookup 'nosuch' is not registered on provider 'default' "
            f"({type(provider._adapter).__name__})"
        )

    def test_unknown_lookup_fails_when_filter_is_called(self, test_domain):
        query = test_domain.repository_for(Person)._dao.query

        with pytest.raises(NotImplementedError) as exc_info:
            query.filter(first_name__nosuch="x")

        assert "Lookup 'nosuch' is not registered" in str(exc_info.value)

    def test_unknown_lookup_in_a_q_object_fails_when_the_query_runs(self, test_domain):
        query = test_domain.repository_for(Person)._dao.query.filter(
            Q(first_name__nosuch="x")
        )

        with pytest.raises(NotImplementedError) as exc_info:
            query.all()

        assert "Lookup 'nosuch' is not registered" in str(exc_info.value)


@pytest.mark.requires(DatabaseCapabilities.CRUD)
class TestDAOLookupRegistration:
    @pytest.fixture
    def sample_lookup_cls(self):
        from protean.adapters.database.sqlalchemy import SADatabase
        from protean.port.dao import LookupPort

        @SADatabase.register_lookup
        class SampleLookup(LookupPort):
            lookup_name = "sample"

            def __init__(self, source, target, *, database_model_cls=None):
                self.source, self.target = source, target
                self.database_model_cls = database_model_cls

            def as_expression(self):
                return "{} {} {}".format(self.source, "<<<>>>", self.target)

        return SampleLookup

    def test_initialization_of_a_lookup_object(self, sample_lookup_cls):
        lookup = sample_lookup_cls("src", "trg")
        assert lookup.as_expression() == "src <<<>>> trg"

    def test_registration_of_a_lookup_to_an_adapter(self, sample_lookup_cls):
        from protean.adapters.database.sqlalchemy import SADatabase

        assert SADatabase.get_lookups().get("sample") == sample_lookup_cls


class Contact(Aggregate):
    first_name: str = field(max_length=50)
    last_name: str = field(max_length=50)
    age: int = 21
    nickname: str | None = field(max_length=50, default=None)


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestIsNullAndRangeLookups:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Contact)
        test_domain.init(traverse=False)

    def _seed(self, test_domain):
        repo = test_domain.repository_for(Contact)
        repo.add(
            Contact(first_name="Alice", last_name="Wonder", age=30, nickname="Ace")
        )
        repo.add(Contact(first_name="Bob", last_name="Wonder", age=40))
        repo.add(Contact(first_name="Carol", last_name="Other", age=25))

    def test_isnull_true_returns_rows_with_null_field(self, test_domain):
        self._seed(test_domain)
        repo = test_domain.repository_for(Contact)
        assert repo.query.filter(nickname__isnull=True).count() == 2

    def test_isnull_false_returns_rows_with_non_null_field(self, test_domain):
        self._seed(test_domain)
        repo = test_domain.repository_for(Contact)
        result = repo.query.filter(nickname__isnull=False).all().items
        assert len(result) == 1
        assert result[0].nickname == "Ace"

    def test_isnull_combined_with_other_predicates(self, test_domain):
        self._seed(test_domain)
        repo = test_domain.repository_for(Contact)
        result = repo.query.filter(nickname__isnull=True, age__gte=35).all().items
        assert len(result) == 1
        assert result[0].first_name == "Bob"

    def test_lt_excludes_the_boundary_value(self, test_domain):
        self._seed(test_domain)
        repo = test_domain.repository_for(Contact)
        # The ages are 30, 40 and 25.
        result = repo.query.filter(age__lt=30).all().items
        assert {c.age for c in result} == {25}

    def test_lte_includes_the_boundary_value(self, test_domain):
        self._seed(test_domain)
        repo = test_domain.repository_for(Contact)
        result = repo.query.filter(age__lte=30).all().items
        assert {c.age for c in result} == {25, 30}


class RetryTask(Aggregate):
    retry_count: int = 0
    max_retries: int = 3


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
@pytest.mark.requires_any(
    DatabaseCapabilities.TRANSACTIONS, DatabaseCapabilities.SIMULATED_TRANSACTIONS
)
class TestFColumnExpression:
    """Skip Elasticsearch, whose adapter raises ``NotImplementedError`` for ``F``.

    Elasticsearch needs a Painless script query to compare two columns, and the
    adapter does not build one. The Elasticsearch tests check that error in
    ``elasticsearch_repo/test_f_expression.py``. The reason for this tier is in
    ADR-0023.
    """

    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(RetryTask)
        test_domain.init(traverse=False)

    def _seed(self, test_domain):
        repo = test_domain.repository_for(RetryTask)
        repo.add(RetryTask(retry_count=1, max_retries=3))
        repo.add(RetryTask(retry_count=3, max_retries=3))
        repo.add(RetryTask(retry_count=5, max_retries=3))

    def test_lt_compares_two_columns(self, test_domain):
        self._seed(test_domain)
        repo = test_domain.repository_for(RetryTask)
        result = repo.query.filter(retry_count__lt=F("max_retries")).all().items
        assert len(result) == 1
        assert result[0].retry_count == 1

    def test_gte_compares_two_columns(self, test_domain):
        self._seed(test_domain)
        repo = test_domain.repository_for(RetryTask)
        result = repo.query.filter(retry_count__gte=F("max_retries")).all().items
        assert {r.retry_count for r in result} == {3, 5}


@pytest.mark.requires(
    DatabaseCapabilities.CRUD,
    DatabaseCapabilities.FILTER,
    DatabaseCapabilities.ORDERING,
)
class TestFilterNames:
    @pytest.fixture
    def repo(self, test_domain, db):
        repo = test_domain.repository_for(Shipment)
        repo.add(Shipment(id="s1", code="A", to=Address(street="1 Main", city="Pune")))
        repo.add(Shipment(id="s2", code="B", to=Address(street="2 Main", city="Goa")))
        repo.add(Shipment(id="s3", code="C"))
        return repo

    @pytest.mark.parametrize(
        ("criteria", "ids"),
        [
            (Q(to__city="Pune"), ["s1"]),
            (Q(to__city__contains="oa"), ["s2"]),
            (Q(to__city__isnull=True), ["s3"]),
            (Q(code="A") | Q(to__city="Goa"), ["s1", "s2"]),
            (~Q(code="A") & Q(to__street__startswith="2"), ["s2"]),
        ],
    )
    def test_a_positional_q_takes_fields_and_paths(self, repo, criteria, ids):
        found = repo.query.filter(criteria).order_by("id").all().items

        assert [shipment.id for shipment in found] == ids

    def test_a_whole_value_object_raises_and_lists_its_paths(self, repo):
        with pytest.raises(KeyError) as err:
            repo.query.filter(to=Address(street="1 Main", city="Pune"))

        assert err.value.args[0] == (
            "`to` on `Shipment` is a value object, and a query names one of its "
            "attributes: `to__street`, `to__city`"
        )

    @pytest.mark.parametrize(
        ("stored", "name"), [("shipment_code", "code"), ("to_city", "to__city")]
    )
    def test_a_stored_name_raises_and_names_the_domain_name(self, repo, stored, name):
        with pytest.raises(KeyError, match=f"takes the domain name: `{name}`"):
            repo.query.filter(Q(code="A") | Q(**{stored: "A"}))

    def test_a_renamed_field_takes_its_field_name(self, repo):
        assert repo.get("s1").code == "A"
        assert repo.query.filter(code="A").all().first.id == "s1"
        assert [s.id for s in repo.query.order_by("-code").all().items] == [
            "s3",
            "s2",
            "s1",
        ]
        record = repo.query.filter(code="A").only("code").all().first
        assert record["code"] == "A"
        assert "shipment_code" not in record
        assert repo._dao.delete_all(Q(code="A")) == 1
        assert repo._dao.count(Q()) == 2
