import sys
from collections.abc import Iterator
from types import ModuleType

import pytest

from tests.docs.support import close_added_examples, load_example

pytestmark = pytest.mark.no_test_domain


@pytest.fixture
def example() -> Iterator[ModuleType]:
    """Load the guide's example, which initializes its domain, and close it after the test.

    The docs tests load the same example, and a domain left open here would
    still claim the example's folder when they do.
    """
    before = set(sys.modules)
    try:
        yield load_example("guides/change-state/008/domain.py")
    finally:
        close_added_examples(before)


def test_application_service_method_invocation(example):
    with example.auth.domain_context():
        service = example.UserApplicationServices()

        user_id = service.register_user(email="john.doe@gmail.com", name="John Doe")
        assert user_id is not None

        service.activate_user(user_id)
        user = example.auth.repository_for(example.User).get(user_id)
        assert user.status == "ACTIVE"
