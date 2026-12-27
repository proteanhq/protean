# isort: skip_file
from protean import Domain
from protean.core.aggregate import BaseAggregate
from protean.fields import String


class Customer(BaseAggregate):
    name = String(max_length=50, referenced_as="full_name")


def test_customer():
    d = Domain()
    d.register(Customer, schema_name="crm_customers")
    d.init(traverse=False)
