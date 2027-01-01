import pytest

from tests.docs.support import load_example

pytestmark = pytest.mark.no_test_domain


def test_the_published_event_is_marked_published():
    example = load_example(
        "patterns/publishing-events-to-external-brokers/001/domain.py"
    )

    assert example.OrderShipped.meta_.published is True
