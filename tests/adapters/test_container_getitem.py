"""``Databases`` and ``Caches`` follow the ``MutableMapping`` contract.

The contract requires ``KeyError`` for a missing or uninitialised key.
"""

import pytest

from protean.adapters.database import Databases
from protean.infra.cache import Caches


def test_caches_getitem_raises_keyerror_when_uninitialized(test_domain):
    caches = Caches(test_domain)
    with pytest.raises(KeyError):
        caches["default"]


def test_providers_getitem_raises_keyerror_when_uninitialized(test_domain):
    providers = Databases(test_domain)
    with pytest.raises(KeyError):
        providers["default"]
