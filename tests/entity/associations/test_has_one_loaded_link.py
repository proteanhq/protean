"""A loaded ``HasOne`` child links to its parent with the parent's identity value (#2588)."""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.fields import HasOne, String
from protean.infra.dao import DAO


class Order(BaseAggregate):
    number = String(required=True)
    receipt = HasOne("Receipt")


class Receipt(BaseEntity):
    text = String(required=True)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.config["identity_type"] = "uuid"
    test_domain.register(Order)
    test_domain.register(Receipt, part_of=Order)
    test_domain.init(traverse=False)


@pytest.fixture
def stored_order(test_domain):
    order = Order(number="1", receipt=Receipt(text="r"))
    test_domain.repository_for(Order).add(order)
    return order


@pytest.mark.database
@pytest.mark.usefixtures("db")
class TestALoadedReceiptUnderUuidIdentity:
    def test_the_link_equals_the_parent_identity(self, test_domain, stored_order):
        loaded = test_domain.repository_for(Order).get(stored_order.id)

        assert loaded.receipt is not None
        assert loaded.receipt.order_id == loaded.id
        assert loaded.receipt.state_.is_changed is False

    def test_assigning_the_loaded_receipt_back_writes_only_the_order(
        self, test_domain, stored_order, monkeypatch
    ):
        saved = []
        original_save = DAO.save

        def save(self, entity_obj, **kwargs):
            saved.append(type(entity_obj))
            return original_save(self, entity_obj, **kwargs)

        monkeypatch.setattr(DAO, "save", save)

        repo = test_domain.repository_for(Order)
        loaded = repo.get(stored_order.id)
        loaded.receipt = loaded.receipt

        repo.add(loaded)

        assert saved == [Order]
        assert repo.get(stored_order.id)._version == 1
