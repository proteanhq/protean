import pytest

from tests.adapters.database.test_capabilities import (
    _DECLARED_CAPABILITIES,
    _expected_capabilities,
)


def test_configured_provider_declares_its_row(adapter):
    provider_class = type(adapter)
    # The table lists only the providers that ship with Protean.
    if not provider_class.__module__.startswith("protean."):
        pytest.skip(f"{provider_class.__name__} is not a built-in provider")
    assert provider_class.__name__ in _DECLARED_CAPABILITIES

    assert adapter.capabilities == _expected_capabilities(provider_class.__name__)
