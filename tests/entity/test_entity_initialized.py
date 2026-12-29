import pytest

from protean import Aggregate, Entity
from protean.core.entity import invariant
from protean.exceptions import ValidationError
from protean.fields import field


class Store(Aggregate):
    name: str | None = field(max_length=50, default=None)


class Item(Entity, part_of=Store):
    name: str = field(max_length=10)
    price: float
    quantity: int = 0

    @invariant.post
    def check_price_is_positive(self):
        if self.price <= 0:
            raise ValidationError({"price": ["Price must be positive"]})


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Store)
    test_domain.register(Item)
    test_domain.init(traverse=False)


class TestEntityInitializedFlag:
    def test_initialized_is_true_after_successful_initialization(self):
        item = Item(name="Widget", price=10.0, quantity=5)

        assert item._initialized is True

    def test_initialized_is_true_with_default_values(self):
        item = Item(name="Widget", price=10.0)

        assert item._initialized is True
        assert item.quantity == 0
