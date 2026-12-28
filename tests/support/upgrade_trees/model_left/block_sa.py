# isort: skip_file
from protean import Aggregate, Domain
from protean.fields import String

try:
    import sqlalchemy as sa
except ImportError:
    sa = None

d = Domain()


class Customer(Aggregate):
    name = String(referenced_as="full_name")
