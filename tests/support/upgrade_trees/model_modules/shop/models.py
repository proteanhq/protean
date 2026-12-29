# isort: skip_file
import sqlalchemy as sa
from protean import DatabaseModel
from shop.customers import Customer
from shop.suppliers import Supplier


class CustomerSqliteModel(DatabaseModel, part_of=Customer, database_type="sqlite"):
    pass


class SupplierSqliteModel(DatabaseModel, part_of=Supplier, database_type="sqlite"):
    shipping_address_city = sa.Column("city_name")
