# isort: skip_file
from protean import Aggregate, DatabaseModel
from protean.fields import field


class Party(Aggregate, abstract=True):
    note: str | None = field(max_length=200, default=None)


class Agent(Party, Aggregate):
    code: str | None = field(max_length=10, default=None)


class AgentMemoryModel(DatabaseModel, part_of=Agent, database_type="memory"):
    note = "remark"


class Broker(Party, Aggregate):
    code: str | None = field(max_length=10, default=None)


class BrokerMemoryModel(DatabaseModel, part_of=Broker, database_type="memory"):
    note = "remark"
    code = "broker_code"
