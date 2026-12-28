# isort: skip_file
import protean
from protean.fields import String

d = protean.Domain()


class Customer(protean.Aggregate):
    name = String(referenced_as="full_name")


from protean import DatabaseModel

MODELS = [DatabaseModel]
