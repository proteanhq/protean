import pytest

from tests.docs.support import load_example

pytestmark = pytest.mark.no_test_domain


def test_the_class_statement_registers_the_aggregate():
    example = load_example("guides/compose-a-domain/002/domain.py")

    assert example.domain.registry.elements == {"aggregates": [example.User]}
    assert example.User.meta_.stream_category == (
        f"{example.domain.normalized_name}::user"
    )


def test_class_keywords_set_the_stream_category():
    example = load_example("guides/compose-a-domain/015/domain.py")

    assert example.domain.registry.elements == {"aggregates": [example.User]}
    assert example.User.meta_.stream_category == (
        f"{example.domain.normalized_name}::account"
    )


def test_domain_keyword_registers_the_aggregate_with_options():
    example = load_example("guides/compose-a-domain/014/domain.py")

    assert example.domain.registry.elements == {"aggregates": [example.User]}
    assert example.User.meta_.stream_category == (
        f"{example.domain.normalized_name}::account"
    )
