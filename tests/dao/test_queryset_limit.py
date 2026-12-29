import pytest

from protean import Aggregate
from protean.fields import field


class Item(Aggregate):
    name: str | None = field(max_length=50, default=None)


class TestLimitNoneSurvivesChainedCalls:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Item)
        test_domain.init(traverse=False)

    @pytest.fixture
    def query(self, test_domain):
        repo = test_domain.repository_for(Item)
        for _ in range(150):
            repo.add(Item(name="x"))
        return repo._dao.query

    def test_filter_after_limit_none_fetches_every_record(self, query):
        assert len(query.limit(None).filter(name="x").all().items) == 150

    def test_order_by_after_limit_none_fetches_every_record(self, query):
        assert len(query.limit(None).order_by("name").all().items) == 150

    def test_exclude_after_limit_none_fetches_every_record(self, query):
        assert len(query.limit(None).exclude(name="y").all().items) == 150

    def test_offset_after_limit_none_fetches_the_rest(self, query):
        assert len(query.limit(None).offset(10).all().items) == 140

    def test_only_after_limit_none_fetches_every_record(self, query):
        assert len(query.limit(None).only("name").all().items) == 150

    def test_delete_after_limit_none_and_filter_removes_every_record(self, query):
        assert query.limit(None).filter(name="x").delete() == 150
        assert query.limit(None).all().total == 0

    def test_limit_none_after_filter_fetches_every_record(self, query):
        assert len(query.filter(name="x").limit(None).all().items) == 150

    def test_query_without_a_limit_uses_the_default_limit(self, query):
        assert len(query.filter(name="x").all().items) == 100

    def test_explicit_limit_survives_a_chained_call(self, query):
        assert len(query.limit(5).filter(name="x").all().items) == 5

    def test_clone_copies_a_none_limit(self, query):
        assert query.limit(None)._clone()._limit is None
