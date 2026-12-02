import pytest

from protean import F
from protean.adapters.database import elasticsearch as repo


@pytest.mark.elasticsearch
class TestElasticsearchFExpression:
    def test_comparison_lookup_with_f_raises(self, test_domain):
        lookup = repo.LessThan("retry_count", F("max_retries"))

        # Comparing two columns needs a Painless script query, which the adapter
        # does not build. The adapter raises with a usable message. Silent
        # results would differ from the other adapters.
        with pytest.raises(NotImplementedError) as exc:
            lookup.as_expression()

        message = str(exc.value)
        assert "F('max_retries')" in message
        assert "Elasticsearch" in message
        assert "script" in message

    def test_exact_lookup_with_f_raises(self, test_domain):
        lookup = repo.Exact("retry_count", F("max_retries"))

        with pytest.raises(NotImplementedError):
            lookup.as_expression()

    def test_literal_target_is_unaffected(self, test_domain):
        lookup = repo.LessThan("age", 6)

        assert lookup.as_expression().to_dict() == {"range": {"age": {"lt": 6}}}
