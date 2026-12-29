# isort: skip_file
from protean import Domain
from protean.fields import String

d = Domain()


@d.aggregate
class Customer:
    name = String(referenced_as="full_name")


raise RuntimeError("the command must not import this module")
