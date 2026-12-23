"""The per-test teardown flushes Redis only in a run given ``--redis``."""

from types import SimpleNamespace

import pytest

from tests.conftest import clear_brokers_and_caches


class _Adapter:
    pass


def _adapter_from(module: str) -> _Adapter:
    adapter_cls = type("Adapter", (_Adapter,), {"__module__": module})
    return adapter_cls()


class _Recorder:
    def __init__(self, module: str):
        self._adapter = _adapter_from(module)
        self.cleared = False

    def clear(self) -> None:
        self.cleared = True


def _domain(broker_module: str, cache_module: str) -> SimpleNamespace:
    return SimpleNamespace(
        brokers={"default": _Recorder(broker_module)},
        caches={"default": _Recorder(cache_module)},
    )


@pytest.mark.parametrize(
    "broker_module",
    ["protean.adapters.broker.redis", "protean.adapters.broker.redis_pubsub"],
)
def test_a_run_without_redis_leaves_a_redis_broker_and_cache_alone(broker_module):
    domain = _domain(broker_module, "protean.adapters.cache.redis")

    clear_brokers_and_caches(domain, clear_redis=False)

    assert not domain.brokers["default"].cleared
    assert not domain.caches["default"].cleared


def test_a_run_with_redis_clears_a_redis_broker_and_cache():
    domain = _domain("protean.adapters.broker.redis", "protean.adapters.cache.redis")

    clear_brokers_and_caches(domain, clear_redis=True)

    assert domain.brokers["default"].cleared
    assert domain.caches["default"].cleared


def test_a_run_without_redis_clears_an_in_memory_broker_and_cache():
    domain = _domain("protean.adapters.broker.inline", "protean.adapters.cache.memory")

    clear_brokers_and_caches(domain, clear_redis=False)

    assert domain.brokers["default"].cleared
    assert domain.caches["default"].cleared
