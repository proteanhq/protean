# isort: skip_file
from protean import Aggregate, Domain
from protean.fields import String

d = Domain()
d.config["databases"]["default"] = {"provider": "memory"}


class Customer(Aggregate):
    name = String(referenced_as="full_name")
