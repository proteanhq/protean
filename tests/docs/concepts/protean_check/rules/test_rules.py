import pytest

from tests.docs.support import load_example

pytestmark = pytest.mark.no_test_domain


def _findings(example, code):
    report = example.domain.check(traverse=False)
    return [
        entry
        for entry in [*report["errors"], *report["diagnostics"]]
        if entry["code"] == code
    ]


def test_a_domain_method_that_builds_an_adapter_is_flagged():
    example = load_example(
        "concepts/protean-check/rules/adapter-call-from-domain/001/domain.py"
    )

    findings = _findings(example, "ADAPTER_CALL_IN_DOMAIN")

    assert len(findings) == 1
    assert findings[0]["element"].endswith(".Order")
    assert "`protean.adapters.broker.inline.InlineBroker`" in findings[0]["message"]
    assert "method `provision`" in findings[0]["message"]


def test_a_self_rooted_repository_call_is_not_flagged():
    example = load_example(
        "concepts/protean-check/rules/adapter-call-from-domain/002/domain.py"
    )

    assert example.domain.config["lint"]["check_adapter_calls"] is True
    assert _findings(example, "ADAPTER_CALL_IN_DOMAIN") == []


def test_suppress_checks_silences_the_adapter_call():
    example = load_example(
        "concepts/protean-check/rules/adapter-call-from-domain/003/domain.py"
    )

    assert example.domain.config["lint"]["check_adapter_calls"] is True
    assert _findings(example, "ADAPTER_CALL_IN_DOMAIN") == []


def test_an_indexed_text_field_is_flagged():
    example = load_example(
        "concepts/protean-check/rules/unbounded-indexed-string/001/domain.py"
    )

    findings = _findings(example, "UNBOUNDED_INDEXED_STRING")

    assert len(findings) == 1
    assert findings[0]["element"].endswith(".Note")
    assert "Field `body`" in findings[0]["message"]


def test_a_bounded_indexed_string_and_an_unindexed_text_are_not_flagged():
    example = load_example(
        "concepts/protean-check/rules/unbounded-indexed-string/002/domain.py"
    )

    assert _findings(example, "UNBOUNDED_INDEXED_STRING") == []


def test_suppress_checks_silences_the_unbounded_index():
    example = load_example(
        "concepts/protean-check/rules/unbounded-indexed-string/003/domain.py"
    )

    assert _findings(example, "UNBOUNDED_INDEXED_STRING") == []


def test_a_filter_on_an_unindexed_field_is_flagged_and_an_indexed_one_is_not():
    example = load_example(
        "concepts/protean-check/rules/unindexed-filter-path/001/domain.py"
    )

    findings = _findings(example, "UNINDEXED_FILTER_PATH")

    assert len(findings) == 1
    assert findings[0]["element"].endswith(".Order")
    assert "Field `reference`" in findings[0]["message"]
    assert "OrderRepository.by_reference" in findings[0]["message"]


def test_indexing_the_filtered_field_clears_the_finding():
    example = load_example(
        "concepts/protean-check/rules/unindexed-filter-path/002/domain.py"
    )

    assert _findings(example, "UNINDEXED_FILTER_PATH") == []


def test_suppress_checks_silences_the_unindexed_filter():
    example = load_example(
        "concepts/protean-check/rules/unindexed-filter-path/003/domain.py"
    )

    assert _findings(example, "UNINDEXED_FILTER_PATH") == []


def test_an_enum_field_compared_with_text_is_flagged():
    example = load_example(
        "concepts/protean-check/rules/enum-compared-with-raw-value/001/domain.py"
    )

    findings = _findings(example, "ENUM_COMPARED_WITH_RAW_VALUE")

    assert len(findings) == 1
    assert findings[0]["element"].endswith(".Order")
    assert findings[0]["level"] == "warning"
    assert "Method `is_shipped`" in findings[0]["message"]
    assert "`OrderStatus.SHIPPED`" in findings[0]["message"]


def test_an_enum_field_compared_with_its_member_is_not_flagged():
    example = load_example(
        "concepts/protean-check/rules/enum-compared-with-raw-value/002/domain.py"
    )

    assert _findings(example, "ENUM_COMPARED_WITH_RAW_VALUE") == []


def test_suppress_checks_silences_the_enum_comparison():
    example = load_example(
        "concepts/protean-check/rules/enum-compared-with-raw-value/003/domain.py"
    )

    assert _findings(example, "ENUM_COMPARED_WITH_RAW_VALUE") == []
