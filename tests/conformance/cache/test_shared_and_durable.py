"""Each test builds extra adapters from the configuration under test.

Under SHARED and DURABLE, an adapter built from the same config sees the
entries. The extra adapters therefore take the plugin adapter's name, `default`.
"""

from typing import Any

import pytest

from protean.domain import Domain
from protean.infra.cache import Cache
from protean.infra.registry import caches
from protean.port.cache import CacheCapabilities, CachePort


def _build(name: str, domain: Domain, config: dict[str, Any]) -> CachePort:
    return caches.get(config["provider"])(name, domain, dict(config))


@pytest.mark.requires(CacheCapabilities.KEY_VALUE, CacheCapabilities.SHARED)
def test_a_second_adapter_from_the_same_config_reads_the_first_ones_writes(
    adapter, adapter_config, test_domain
):
    second = _build("default", test_domain, adapter_config)
    try:
        adapter.put("shared:::1", {"value": "one"}, 60.0)

        assert second.get("shared:::1") == {"value": "one"}
    finally:
        second.close()


@pytest.mark.requires(CacheCapabilities.KEY_VALUE, CacheCapabilities.DURABLE)
def test_an_entry_outlasts_the_adapter_that_wrote_it(
    adapter, adapter_config, test_domain
):
    writer = _build("default", test_domain, adapter_config)
    try:
        writer.put("durable:::1", {"value": "one"}, 60.0)
    finally:
        writer.close()
    # Closing the plugin's adapter leaves no adapter from the config open when
    # the reader is built. The test closes it only after the write succeeds.
    # When `put` raises, the adapter stays open for the plugin to clear and close.
    adapter.close()

    reader = _build("default", test_domain, adapter_config)
    # The plugin clears and closes the domain's default cache after the test.
    # The test makes the reader that cache before the assertion. The plugin then
    # clears the backend even when the read fails. Building the reader raises
    # only when the constructor rejects the writer's config. The plugin then
    # clears its own closed adapter.
    test_domain.caches["default"] = Cache(reader)

    assert reader.get("durable:::1") == {"value": "one"}
