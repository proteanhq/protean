"""Projections take no ``database_model`` option.

A custom model is declared with ``class Model(DatabaseModel, part_of=<Projection>)``.
Passing ``database_model=`` to the projection itself raises ``ConfigurationError``.
"""

import pytest

from protean import Projection
from protean.exceptions import ConfigurationError
from protean.fields import Identifier, String


class ProductInventory(Projection):
    product_id = Identifier(identifier=True)
    name = String()


def test_registering_a_projection_with_database_model_raises(test_domain):
    with pytest.raises(ConfigurationError) as exc:
        test_domain.register(ProductInventory, database_model="InventoryModel")

    assert "Unknown option" in str(exc.value)
    assert "database_model" in str(exc.value)


def test_declaring_a_projection_with_database_model_raises():
    """The ``database_model`` class keyword raises at class creation."""
    with pytest.raises(ConfigurationError) as exc:

        class InventoryWithDatabaseModel(Projection, database_model="InventoryModel"):
            product_id = Identifier(identifier=True)
            name = String()

    assert "Unknown class keyword" in str(exc.value)
    assert "database_model" in str(exc.value)


def test_a_projection_without_the_option_registers(test_domain):
    test_domain.register(ProductInventory)

    assert "database_model" not in dict(ProductInventory.meta_)
