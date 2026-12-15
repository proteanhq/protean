from __future__ import annotations

import pytest

from protean import Domain, Projection
from protean.exceptions import IncorrectUsageError
from protean.fields import Identifier, String

pytestmark = pytest.mark.no_test_domain


class Token(Projection, cache="default"):
    key = Identifier(identifier=True)
    email = String()


class Plain(Projection):
    key = Identifier(identifier=True)


@pytest.fixture
def domain():
    domain = Domain(name="CacheDoor")
    domain.config["caches"] = {"default": {"provider": "memory"}}
    domain.register(Token)
    domain.register(Plain)
    domain.init(traverse=False)
    yield domain
    domain.close()


class TestTheErrorNamesTheWorkingApi:
    def test_it_says_the_projection_is_cache_backed(self, domain):
        """`repository_for()` on a cache-backed projection names the working API (#1286)."""
        with pytest.raises(IncorrectUsageError) as exc:
            with domain.domain_context():
                domain.repository_for(Token)

        assert "cache-backed" in str(exc.value)

    @pytest.mark.parametrize("api", ["cache_for", "view_for"])
    def test_it_names_both_doors(self, domain, api):
        """Writing goes through `cache_for`, reading through `view_for`."""
        with pytest.raises(IncorrectUsageError) as exc:
            with domain.domain_context():
                domain.repository_for(Token)

        assert f"domain.{api}(Token)" in str(exc.value)

    def test_it_no_longer_talks_about_providers(self, domain):
        with pytest.raises(IncorrectUsageError) as exc:
            with domain.domain_context():
                domain.repository_for(Token)

        assert "No provider configured" not in str(exc.value)

    def test_the_api_it_recommends_actually_works(self, domain):
        with domain.domain_context():
            assert domain.cache_for(Token) is not None
            assert domain.view_for(Token) is not None


class TestProviderBackedProjectionsAreUnaffected:
    def test_a_plain_projection_still_gets_a_repository(self, domain):
        with domain.domain_context():
            assert domain.repository_for(Plain) is not None
