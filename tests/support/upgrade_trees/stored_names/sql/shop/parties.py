# isort: skip_file
import sqlalchemy as sa
from protean import Aggregate, DatabaseModel
from protean.fields import field


class Party(Aggregate, abstract=True):
    note: str | None = field(max_length=200, default=None)


class Agent(Party, Aggregate):
    code: str | None = field(max_length=10, default=None)


class AgentSqliteModel(DatabaseModel, part_of=Agent, database_type="sqlite"):
    note = sa.Column("remark")


class Broker(Party, Aggregate):
    code: str | None = field(max_length=10, default=None)


class BrokerSqliteModel(DatabaseModel, part_of=Broker, database_type="sqlite"):
    note = sa.Column("remark")
    code = sa.Column("broker_code")
