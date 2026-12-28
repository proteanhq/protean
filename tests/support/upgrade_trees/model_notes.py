# isort: skip_file
import sqlalchemy as sa
from protean import DatabaseModel, Domain
from protean.adapters.database.memory import MemoryDatabase
from protean.fields import String
from protean.port.provider import BaseProvider
from sqlalchemy import orm

d = Domain()


@d.aggregate
class Customer:
    name = String()
    email = String()
    city = String()
    nick = String()


class UntypedModel(DatabaseModel, part_of=Customer):
    name = "untyped_name"
    email = sa.Column("untyped_email", sa.Text)
    city = sa.Column(sa.Text)
    nick = orm.mapped_column("untyped_nick", sa.String)
    _private = "untyped_private"


class SharedModel(DatabaseModel, abstract=True):
    city = "shared_city"
    nick = sa.Column("shared_nick", sa.Text)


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


class LegacyDatabase(BaseProvider):
    pass


class ModernDatabase(BaseProvider):
    database_model_class = object


class MyMemory(MemoryDatabase):
    pass


@d.aggregate
class Agent:
    phone = String()


class AgentModel(DatabaseModel, part_of=Agent):
    schema_name = "agents"
    colour = "red"
