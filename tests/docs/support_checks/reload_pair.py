"""Two tests that load one example in a row.

``test_support.py`` runs this file in a child pytest with the random order
off, so the first test always runs before the second.
"""

import pytest

from protean import Domain
from tests.docs.support import load_example

pytestmark = pytest.mark.no_test_domain

_FIRST_LOAD: dict[str, Domain] = {}


def test_an_example_loads_in_a_first_test():
    module = load_example("guides/getting-started/hello/domain.py")

    _FIRST_LOAD["domain"] = module.domain
    assert not module.domain._closed


def test_the_same_example_loads_again_in_a_second_test():
    # The second load claims the folder the first domain held, so it passes
    # only if the autouse fixture closed the first test's domain.
    assert _FIRST_LOAD["domain"]._closed

    module = load_example("guides/getting-started/hello/domain.py")

    assert module.domain is not _FIRST_LOAD["domain"]
    assert module.domain._validated
