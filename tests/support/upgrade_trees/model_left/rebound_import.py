# isort: skip_file
# ruff: noqa: F401
import sqlalchemy as sa
from protean import Aggregate, DatabaseModel, Domain
from protean.fields import String

d = Domain()
slot = "rebinding"


class Customer(Aggregate):
    name = String(referenced_as="full_name")
