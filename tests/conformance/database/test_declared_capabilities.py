from tests.adapters.database.test_capabilities import (
    _DECLARED_CAPABILITIES,
    _expected_capabilities,
)


def test_configured_provider_declares_its_row(adapter):
    class_name = type(adapter).__name__
    assert class_name in _DECLARED_CAPABILITIES

    assert adapter.capabilities == _expected_capabilities(class_name)
