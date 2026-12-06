from datetime import datetime

import pytest

from protean.core.aggregate import BaseAggregate
from protean.fields import Boolean, Date, DateTime, Float, Integer, String
from tests.shared import provider_adapter


class DummyEntity(BaseAggregate):
    """An aggregate with one field of each type the keyword field detection covers."""

    name: String(max_length=100, required=True)
    description: String(max_length=500)
    age: Integer()
    score: Float()
    count: Integer(default=0)
    is_active: Boolean(default=True)
    created_at: DateTime(default=datetime.now)
    birth_date: Date()


class MinimalEntity(BaseAggregate):
    """The case where every field maps to Keyword."""

    title: String(max_length=100, required=True)
    content: String(max_length=1000)


class NumericEntity(BaseAggregate):
    """An aggregate with only numeric fields."""

    value: Integer()
    ratio: Float()
    enabled: Boolean()
    timestamp: DateTime()


@pytest.mark.elasticsearch
class TestFieldTypeDetectionIntegration:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(DummyEntity)
        test_domain.register(MinimalEntity)
        test_domain.register(NumericEntity)
        test_domain.init(traverse=False)

    def test_comprehensive_field_type_detection(self, test_domain):
        provider = provider_adapter(test_domain, "default")

        # A String of 8191 characters or fewer maps to Keyword, so the String
        # fields need no ``.keyword`` sub-field.
        test_keyword_fields = provider._compute_keyword_fields(DummyEntity)
        assert test_keyword_fields == set()

    def test_minimal_entity_all_string_fields(self, test_domain):
        provider = provider_adapter(test_domain, "default")
        keyword_fields = provider._compute_keyword_fields(MinimalEntity)

        assert keyword_fields == set()

    def test_numeric_entity_no_keyword_fields(self, test_domain):
        provider = provider_adapter(test_domain, "default")
        keyword_fields = provider._compute_keyword_fields(NumericEntity)

        assert keyword_fields == set()

    def test_end_to_end_filtering_with_cached_field_types(self, test_domain):
        dao = test_domain.repository_for(DummyEntity)._dao

        assert hasattr(dao.database_model_cls, "_keyword_fields")

        dao.create(
            name="Test Entity",
            description="A test description",
            age=25,
            score=95.5,
            is_active=True,
            count=10,
        )

        string_results = dao.query.filter(name="Test Entity")
        assert string_results.total == 1

        desc_results = dao.query.filter(description="A test description")
        assert desc_results.total == 1

        age_results = dao.query.filter(age=25)
        assert age_results.total == 1

        score_results = dao.query.filter(score=95.5)
        assert score_results.total == 1

        active_results = dao.query.filter(is_active=True)
        assert active_results.total == 1

        combined_results = dao.query.filter(name="Test Entity", age=25, is_active=True)
        assert combined_results.total == 1

    def test_field_type_detection_with_in_lookup(self, test_domain):
        dao = test_domain.repository_for(DummyEntity)._dao

        dao.create(name="John", age=25, score=95.5, is_active=True)
        dao.create(name="Jane", age=30, score=88.0, is_active=False)
        dao.create(name="Bob", age=35, score=92.0, is_active=True)

        name_results = dao.query.filter(name__in=["John", "Jane"])
        assert name_results.total == 2

        age_results = dao.query.filter(age__in=[25, 30])
        assert age_results.total == 2

        score_results = dao.query.filter(score__in=[95.5, 88.0])
        assert score_results.total == 2

        active_results = dao.query.filter(is_active__in=[True])
        assert active_results.total == 2

    def test_field_type_detection_with_wildcard_lookups(self, test_domain):
        dao = test_domain.repository_for(DummyEntity)._dao

        dao.create(name="Johnson", description="Detailed description", age=25)
        dao.create(name="Jackson", description="Short desc", age=30)

        contains_results = dao.query.filter(name__contains="son")
        assert contains_results.total == 2

        starts_results = dao.query.filter(name__startswith="Jo")
        assert starts_results.total == 1

        ends_results = dao.query.filter(name__endswith="son")
        assert ends_results.total == 2

        desc_contains = dao.query.filter(description__contains="desc")
        assert desc_contains.total == 2

    def test_case_sensitive_vs_insensitive_filtering(self, test_domain):
        dao = test_domain.repository_for(DummyEntity)._dao

        dao.create(name="John", description="Test Description")
        dao.create(name="jane", description="test description")

        exact_results = dao.query.filter(name__exact="John")
        assert exact_results.total == 1

        exact_lower = dao.query.filter(name__exact="john")
        assert exact_lower.total == 0

        # ``iexact`` sets ``case_insensitive`` on the term query, which works on
        # Keyword fields.
        iexact_results = dao.query.filter(name__iexact="JOHN")
        assert iexact_results.total == 1

        iexact_lower = dao.query.filter(name__iexact="john")
        assert iexact_lower.total == 1

    def test_id_field_special_handling(self, test_domain):
        dao = test_domain.repository_for(DummyEntity)._dao

        entity = dao.create(name="Test", age=25)
        entity_id = entity.id

        id_results = dao.query.filter(id=entity_id)
        assert id_results.total == 1

        retrieved = dao.get(entity_id)
        assert retrieved.id == entity_id
        assert retrieved.name == "Test"


@pytest.mark.elasticsearch
class TestFieldTypeDetectionEdgeCases:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(DummyEntity)
        test_domain.init(traverse=False)

    def test_unknown_field_behavior(self, test_domain):
        dao = test_domain.repository_for(DummyEntity)._dao

        from protean.adapters.database.elasticsearch import Exact

        lookup = Exact("unknown_field", "value")
        lookup.database_model_cls = dao.database_model_cls

        query_dict = lookup.as_expression().to_dict()
        assert query_dict == {"term": {"unknown_field": "value"}}

    def test_lookup_without_database_model_class(self, test_domain):
        from protean.adapters.database.elasticsearch import Exact

        lookup = Exact("name", "value")

        query_dict = lookup.as_expression().to_dict()
        assert query_dict == {"term": {"name": "value"}}

    def test_empty_keyword_fields_set(self, test_domain):
        provider = provider_adapter(test_domain, "default")
        keyword_fields = provider._compute_keyword_fields(NumericEntity)

        assert isinstance(keyword_fields, set)
        assert len(keyword_fields) == 0

    def test_field_type_consistency_across_operations(self, test_domain):
        dao = test_domain.repository_for(DummyEntity)._dao
        keyword_fields = dao.database_model_cls._keyword_fields

        assert keyword_fields == set()

        from protean.adapters.database.elasticsearch import (
            Contains,
            Endswith,
            Exact,
            In,
            Startswith,
        )

        string_field = "name"
        string_lookups = [
            (Exact, "John"),
            (In, ["John", "Jane"]),
            (Contains, "Jo"),
            (Startswith, "J"),
            (Endswith, "n"),
        ]

        for lookup_class, value in string_lookups:
            lookup = lookup_class(string_field, value)
            lookup.database_model_cls = dao.database_model_cls
            query_dict = lookup.as_expression().to_dict()

            field_used = next(iter(query_dict.values()))
            if isinstance(field_used, dict):
                field_name = next(iter(field_used.keys()))
                assert not field_name.endswith(".keyword"), (
                    f"{lookup_class.__name__} should NOT use .keyword for Keyword-mapped field"
                )
