import pytest

from protean.adapters.database import elasticsearch as repo


@pytest.mark.elasticsearch
class TestLookup:
    def test_exact_lookup(self, test_domain):
        lookup = repo.Exact("first_name", "John")

        assert lookup.as_expression().to_dict() == {"term": {"first_name": "John"}}

    def test_in_lookup(self, test_domain):
        lookup = repo.In("first_name", ["John"])

        assert lookup.as_expression().to_dict() == {"terms": {"first_name": ["John"]}}

    def test_gt_lookup(self, test_domain):
        lookup = repo.GreaterThan("age", 6)

        assert lookup.as_expression().to_dict() == {"range": {"age": {"gt": 6}}}

    def test_gte_lookup(self, test_domain):
        lookup = repo.GreaterThanOrEqual("age", 6)

        assert lookup.as_expression().to_dict() == {"range": {"age": {"gte": 6}}}

    def test_lt_lookup(self, test_domain):
        lookup = repo.LessThan("age", 6)

        assert lookup.as_expression().to_dict() == {"range": {"age": {"lt": 6}}}

    def test_lte_lookup(self, test_domain):
        lookup = repo.LessThanOrEqual("age", 6)

        assert lookup.as_expression().to_dict() == {"range": {"age": {"lte": 6}}}

    def test_contains_lookup(self, test_domain):
        lookup = repo.Contains("first_name", "John")

        assert lookup.as_expression().to_dict() == {
            "wildcard": {"first_name": {"value": "*John*"}}
        }

    def test_startswith_lookup(self, test_domain):
        lookup = repo.Startswith("first_name", "John")

        assert lookup.as_expression().to_dict() == {
            "wildcard": {"first_name": {"value": "John*"}}
        }

    def test_endswith_lookup(self, test_domain):
        lookup = repo.Endswith("first_name", "John")

        assert lookup.as_expression().to_dict() == {
            "wildcard": {"first_name": {"value": "*John"}}
        }


@pytest.mark.elasticsearch
class TestLookupFieldTypeDetection:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        from .elements import Alien, Person

        test_domain.register(Person)
        test_domain.register(Alien)
        test_domain.init(traverse=False)
        self.Person = Person
        self.Alien = Alien

    def test_exact_lookup_queries_keyword_mapped_string_fields_directly(
        self, test_domain
    ):
        dao = test_domain.repository_for(self.Person)._dao

        lookup = repo.Exact(
            "first_name", "John", database_model_cls=dao.database_model_cls
        )

        # String fields map to Keyword, so the query needs no ``.keyword`` subfield.
        query_dict = lookup.as_expression().to_dict()
        assert query_dict == {"term": {"first_name": "John"}}

    def test_exact_lookup_no_keyword_for_numeric_fields(self, test_domain):
        dao = test_domain.repository_for(self.Person)._dao

        lookup = repo.Exact("age", 25, database_model_cls=dao.database_model_cls)

        query_dict = lookup.as_expression().to_dict()
        assert query_dict == {"term": {"age": 25}}

    def test_exact_lookup_no_keyword_for_id_field(self, test_domain):
        dao = test_domain.repository_for(self.Person)._dao

        lookup = repo.Exact("id", "some-id", database_model_cls=dao.database_model_cls)

        query_dict = lookup.as_expression().to_dict()
        assert query_dict == {"term": {"id": "some-id"}}

    def test_in_lookup_uses_keyword_for_string_fields(self, test_domain):
        dao = test_domain.repository_for(self.Person)._dao

        lookup = repo.In(
            "first_name", ["John", "Jane"], database_model_cls=dao.database_model_cls
        )

        query_dict = lookup.as_expression().to_dict()
        assert query_dict == {"terms": {"first_name": ["John", "Jane"]}}

    def test_in_lookup_no_keyword_for_numeric_fields(self, test_domain):
        dao = test_domain.repository_for(self.Person)._dao

        lookup = repo.In("age", [25, 30], database_model_cls=dao.database_model_cls)

        query_dict = lookup.as_expression().to_dict()
        assert query_dict == {"terms": {"age": [25, 30]}}

    def test_contains_lookup_uses_keyword_for_string_fields(self, test_domain):
        dao = test_domain.repository_for(self.Person)._dao

        lookup = repo.Contains(
            "first_name", "Jo", database_model_cls=dao.database_model_cls
        )

        query_dict = lookup.as_expression().to_dict()
        assert query_dict == {"wildcard": {"first_name": {"value": "*Jo*"}}}

    def test_contains_lookup_no_keyword_for_numeric_fields(self, test_domain):
        dao = test_domain.repository_for(self.Person)._dao

        lookup = repo.Contains("age", "2", database_model_cls=dao.database_model_cls)

        query_dict = lookup.as_expression().to_dict()
        assert query_dict == {"wildcard": {"age": {"value": "*2*"}}}

    def test_startswith_lookup_uses_keyword_for_string_fields(self, test_domain):
        dao = test_domain.repository_for(self.Person)._dao

        lookup = repo.Startswith(
            "last_name", "Doe", database_model_cls=dao.database_model_cls
        )

        query_dict = lookup.as_expression().to_dict()
        assert query_dict == {"wildcard": {"last_name": {"value": "Doe*"}}}

    def test_endswith_lookup_uses_keyword_for_string_fields(self, test_domain):
        dao = test_domain.repository_for(self.Person)._dao

        lookup = repo.Endswith(
            "last_name", "son", database_model_cls=dao.database_model_cls
        )

        query_dict = lookup.as_expression().to_dict()
        assert query_dict == {"wildcard": {"last_name": {"value": "*son"}}}

    def test_lookup_fallback_when_no_cached_info(self, test_domain):
        lookup = repo.Exact("first_name", "John")

        # String fields map to Keyword, so a lookup with no model class also
        # queries the field with no ``.keyword`` subfield.
        query_dict = lookup.as_expression().to_dict()
        assert query_dict == {"term": {"first_name": "John"}}

    def test_iexact_lookup_uses_case_insensitive_flag(self, test_domain):
        dao = test_domain.repository_for(self.Person)._dao

        lookup = repo.IExact(
            "first_name", "John", database_model_cls=dao.database_model_cls
        )

        query_dict = lookup.as_expression().to_dict()
        assert query_dict == {
            "term": {"first_name": {"value": "John", "case_insensitive": True}}
        }
