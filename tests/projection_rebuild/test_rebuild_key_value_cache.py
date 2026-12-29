"""Rebuilding a cache-backed projection whose cache cannot match patterns.

The rebuild removes the projection's entries by pattern before it replays any
event, so a cache without `CacheCapabilities.PATTERN_MATCH` stops it there.
"""

import pytest

from protean import Projection, Projector, current_domain
from protean.core.projector import on
from protean.exceptions import NotSupportedError
from protean.fields import auto
from protean.infra.registry import caches as cache_registry
from tests.cache.test_cache_service import KeyValueCache

from .elements import Registered, User

handled: list[str] = []


class CachedSummaryInPlainCache(Projection, cache="plain"):
    user_id: str = auto(identifier=True)
    name: str | None = None


class UserDirectory(Projection):
    user_id: str = auto(identifier=True)
    name: str | None = None


class DirectoryProjector(Projector, projector_for=UserDirectory, aggregates=[User]):
    @on(Registered)
    def on_registered(self, event: Registered):
        handled.append(f"directory:{event.user_id}")
        current_domain.repository_for(UserDirectory).add(
            UserDirectory(user_id=event.user_id, name=event.name)
        )


class RecordingProjector(
    Projector, projector_for=CachedSummaryInPlainCache, aggregates=[User]
):
    @on(Registered)
    def on_registered(self, event: Registered):
        handled.append(event.user_id)
        current_domain.cache_for(CachedSummaryInPlainCache).add(
            CachedSummaryInPlainCache(user_id=event.user_id, name=event.name)
        )


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    cache_registry.register(
        "key_value_only", f"{KeyValueCache.__module__}.{KeyValueCache.__qualname__}"
    )
    try:
        test_domain.config["caches"]["plain"] = {"provider": "key_value_only"}
        test_domain.register(User)
        test_domain.register(Registered)
        # Registered before `CachedSummaryInPlainCache`, so a rebuild of every projection
        # reaches it first.
        test_domain.register(UserDirectory)
        test_domain.register(DirectoryProjector)
        test_domain.register(CachedSummaryInPlainCache)
        test_domain.register(RecordingProjector)
        test_domain.init(traverse=False)
        yield
    finally:
        handled.clear()
        cache_registry._paths.pop("key_value_only", None)


def _register_user() -> User:
    user = User.register(email="ada@example.com", name="Ada")
    current_domain.repository_for(User).add(user)
    assert sorted(handled) == sorted([user.id, f"directory:{user.id}"])
    handled.clear()
    return user


def test_rebuild_raises_before_any_event_is_replayed(test_domain):
    user = _register_user()
    cache = test_domain.cache_for(CachedSummaryInPlainCache)

    with pytest.raises(NotSupportedError) as exc:
        test_domain.rebuild_projection(CachedSummaryInPlainCache)

    assert "CacheCapabilities.PATTERN_MATCH" in str(exc.value)
    assert handled == []
    assert cache.get(cache.key_for(CachedSummaryInPlainCache, user.id)) is not None


def test_rebuild_of_every_projection_raises_before_any_is_truncated(test_domain):
    user = _register_user()

    with pytest.raises(NotSupportedError) as exc:
        test_domain.rebuild_all_projections()

    assert "CachedSummaryInPlainCache" in str(exc.value)
    assert "CacheCapabilities.PATTERN_MATCH" in str(exc.value)
    assert handled == []
    directory = current_domain.repository_for(UserDirectory).get(user.id)
    assert directory.name == "Ada"
