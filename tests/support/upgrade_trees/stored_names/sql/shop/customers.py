# isort: skip_file
from typing import Any

import sqlalchemy as sa
from protean import Aggregate, DatabaseModel, Entity
from protean.fields import auto, field
from shop.addresses import Address


class Customer(Aggregate):
    customer_id: str = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)
    shipping_address: Address | None = None
    contacts: list["Contact"] = field(via="customer_customer_key", default_factory=list)
    tags: list[str] = field(default_factory=list)
    meta: dict[str, Any] | list[Any] = field(default_factory=dict)


class CustomerSqliteModel(DatabaseModel, part_of=Customer, database_type="sqlite"):
    shipping_address_city = sa.Column("town")
    customer_id = sa.Column("customer_key")
    name = sa.Column("full_name")
    tags = sa.Column("labels")
    meta = sa.Column("extra")


class Contact(Entity, part_of=Customer):
    phone: str | None = field(max_length=20, default=None)


class ContactSqliteModel(DatabaseModel, part_of=Contact, database_type="sqlite"):
    phone = sa.Column("phone_number")
