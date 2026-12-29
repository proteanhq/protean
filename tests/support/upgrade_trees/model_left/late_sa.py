# isort: skip_file
from protean import Aggregate, Domain
from protean.fields import String

d = Domain()


class Customer(Aggregate):
    name = String(referenced_as="full_name")


import sqlalchemy as sa

METADATA = sa.MetaData()
