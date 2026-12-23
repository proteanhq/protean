import warnings

import pytest

from protean._deprecation import ProteanDeprecationWarning
from tests.docs.support import load_example, module_name_for

pytestmark = pytest.mark.no_test_domain


@pytest.fixture
def superseded_example():
    module = load_example("reference/compatibility/002/domain.py")
    with module.domain.domain_context():
        yield module


def test_raising_the_deprecated_event_warns_once_naming_the_successor(
    superseded_example,
):
    order = superseded_example.Order(customer_id="c-1")

    with warnings.catch_warnings(record=True) as record:
        warnings.simplefilter("always")
        order.raise_(superseded_example.OrderPlaced())
        order.raise_(superseded_example.OrderPlaced())

    deprecations = [
        w for w in record if issubclass(w.category, ProteanDeprecationWarning)
    ]
    assert [str(w.message) for w in deprecations] == [
        (
            "Event `OrderPlaced` is deprecated. Use `OrderPlacedV2` instead. "
            "Will be removed in v0.19."
        )
    ]


def test_deprecated_element_diagnostic_names_the_successor(superseded_example):
    module = module_name_for("reference/compatibility/002/domain.py")
    diagnostics = [
        d
        for d in superseded_example.domain.to_ir()["diagnostics"]
        if d["code"] == "DEPRECATED_ELEMENT"
    ]

    assert [d["message"] for d in diagnostics] == [
        (
            "`OrderPlaced` is deprecated since v0.16, scheduled for removal in v0.19; "
            f"superseded by `{module}.OrderPlacedV2`"
        )
    ]
