"""A memory database model that renames a field with a string."""

from protean import Aggregate, DatabaseModel
from protean.fields import field


class Customer(Aggregate):
    name: str | None = field(max_length=50, default=None)


def test_a_renamed_field_saves_and_loads(test_domain):
    class CustomerModel(DatabaseModel, part_of=Customer, database_type="memory"):
        name = "full_name"

    test_domain.register(Customer)
    test_domain.register(CustomerModel)
    test_domain.init(traverse=False)

    customer = Customer(name="Jane")
    test_domain.repository_for(Customer).add(customer)
    loaded = test_domain.repository_for(Customer).get(customer.id)

    assert loaded.name == "Jane"
    model_cls = test_domain.repository_for(Customer)._database_model
    assert model_cls.stored_names() == {"id": "id", "name": "full_name"}
