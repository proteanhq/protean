# isort: skip_file
# fmt: off
from protean import Domain
from protean.fields import String

first = Domain(name="first")
second = Domain(name="second")


@first.aggregate
class Customer:
    name = String(max_length=50, referenced_as="full_name")


@second.aggregate(schema_name="")
class Supplier:
    name = String(max_length=50, referenced_as="company")


def build():
    local = Domain(name="local")

    @local.aggregate
    class Agent:
        name = String(max_length=50, referenced_as="label")
    local.init(traverse=False)
    return local


first.init(traverse=False)
second.init(traverse=False)
