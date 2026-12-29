# isort: skip_file
from protean.fields import String
from shop.domain import shop


@shop.aggregate(abstract=True)
class Party:
    note = String(max_length=200, referenced_as="remark")


@shop.aggregate
class Agent(Party):
    code = String(max_length=10)


@shop.aggregate
class Broker(Party):
    code = String(max_length=10, referenced_as="broker_code")
