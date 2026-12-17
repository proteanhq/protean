"""Projections take no ``database_model`` option.

A custom model is registered with ``@domain.database_model(part_of=<Projection>)``.
Passing ``database_model=`` to the projection itself raises ``ConfigurationError``.
"""

import pytest

from protean import Projection
from protean.exceptions import ConfigurationError
from protean.fields import Identifier, String


def test_registering_a_projection_with_database_model_raises(test_domain):
    class ProductInventory(Projection, database_model="InventoryModel"):
        product_id = Identifier(identifier=True)
        name = String()

    with pytest.raises(ConfigurationError) as exc:
        test_domain.register(ProductInventory)

    assert "Unknown option" in str(exc.value)
    assert "database_model" in str(exc.value)


def test_decorating_a_projection_with_database_model_raises(test_domain):
    with pytest.raises(ConfigurationError) as exc:

        class ProductInventory(Projection, database_model="InventoryModel"):
            product_id = Identifier(identifier=True)
            name = String()

        test_domain.register(ProductInventory)

    assert "Unknown option" in str(exc.value)
    assert "database_model" in str(exc.value)


def test_a_projection_without_the_option_registers(test_domain):
    class ProductInventory(Projection):
        product_id = Identifier(identifier=True)
        name = String()

    test_domain.register(ProductInventory)

    assert "database_model" not in dict(ProductInventory.meta_)
