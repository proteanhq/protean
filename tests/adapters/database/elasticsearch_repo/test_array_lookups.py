import contextlib

import pytest
from elasticsearch.exceptions import NotFoundError

from protean import Aggregate
from protean.adapters.database import elasticsearch as repo
from protean.fields import field
from tests.shared import provider_adapter


class Tagged(Aggregate):
    name: str | None = field(max_length=50, default=None)
    tags: list[str] = field(default_factory=list)


# Elasticsearch fields hold several values natively, so ``Any`` and ``Overlap``
# both render a ``terms`` query. The query matches any shared element.
@pytest.mark.elasticsearch
class TestArrayLookupExpressions:
    def test_any_builds_terms_query(self, test_domain):
        lookup = repo.Any("tags", ["red", "blue"])
        assert lookup.as_expression().to_dict() == {"terms": {"tags": ["red", "blue"]}}

    def test_overlap_builds_terms_query(self, test_domain):
        lookup = repo.Overlap("tags", ["red"])
        assert lookup.as_expression().to_dict() == {"terms": {"tags": ["red"]}}

    def test_any_normalises_scalar_target_to_list(self, test_domain):
        lookup = repo.Any("tags", "red")
        assert lookup.as_expression().to_dict() == {"terms": {"tags": ["red"]}}

    def test_any_scalar_uuid_target_is_stringified(self, test_domain):
        from uuid import UUID

        uid = UUID("12345678-1234-5678-1234-567812345678")
        lookup = repo.Any("tags", uid)
        assert lookup.as_expression().to_dict() == {"terms": {"tags": [str(uid)]}}

    def test_any_scalar_f_target_raises(self, test_domain):
        from protean import F

        lookup = repo.Any("tags", F("other"))
        with pytest.raises(NotImplementedError):
            lookup.as_expression()


@pytest.mark.elasticsearch
class TestArrayLookupQueries:
    """Run against a live Elasticsearch index."""

    @pytest.fixture
    def repo_with_data(self, test_domain):
        test_domain.register(Tagged)
        test_domain.init(traverse=False)
        provider = provider_adapter(test_domain, "default")
        provider.create_schema()

        repository = test_domain.repository_for(Tagged)
        repository.add(Tagged(name="a", tags=["red", "blue"]))
        repository.add(Tagged(name="b", tags=["green"]))
        repository.add(Tagged(name="c", tags=["blue", "green"]))

        yield repository

        # Drop only this aggregate's index, leaving the shared ones in place.
        model_cls = repository._dao.database_model_cls
        with contextlib.suppress(NotFoundError):
            model_cls._index.delete(using=provider.get_connection())

    def _names(self, items):
        return sorted(item.name for item in items)

    def test_any_matches_documents_sharing_a_value(self, repo_with_data):
        items = repo_with_data.query.filter(tags__any=["blue"]).all().items
        assert self._names(items) == ["a", "c"]

    def test_any_with_multiple_values(self, repo_with_data):
        items = repo_with_data.query.filter(tags__any=["red", "green"]).all().items
        assert self._names(items) == ["a", "b", "c"]

    def test_any_no_match(self, repo_with_data):
        items = repo_with_data.query.filter(tags__any=["purple"]).all().items
        assert items == []

    def test_overlap_matches_shared_elements(self, repo_with_data):
        items = repo_with_data.query.filter(tags__overlap=["green", "red"]).all().items
        assert self._names(items) == ["a", "b", "c"]
