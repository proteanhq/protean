# isort: skip_file
import sqlalchemy as sa
from protean import DatabaseModel, Domain
from protean.adapters.database.memory import MemoryDatabase
from protean.fields import String
from protean.port.database import BaseDatabase

d = Domain()


@d.aggregate
class Customer:
    name = String()
    email = String()
    city = String()


class UntypedModel(DatabaseModel, part_of=Customer):
    name = "untyped_name"
    email = sa.Column("untyped_email", sa.Text)
    city = sa.Column(sa.Text)
    _private = "untyped_private"


class CustomerMemoryModel(DatabaseModel, part_of=Customer, database_type="memory"):
    email: str = "memory_email"


class CustomerSearchModel(
    DatabaseModel, part_of=Customer, database_type="elasticsearch"
):
    city = "search_city"


class CustomerSqliteModel(DatabaseModel, part_of=Customer, database_type="sqlite"):
    name = sa.Column("sqlite_name", sa.Text)


@d.aggregate
class Supplier:
    title = String(referenced_as="heading")


class LegacyDatabase(BaseDatabase):
    pass


class ModernDatabase(BaseDatabase):
    database_model_class = object


class MyMemory(MemoryDatabase):
    pass
