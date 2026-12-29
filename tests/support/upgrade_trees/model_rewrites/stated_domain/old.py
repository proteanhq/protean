# isort: skip_file
from protean import Aggregate, Domain
from protean.fields import String

d = Domain()


class Customer(Aggregate, domain=d):
    name = String(referenced_as="full_name")


class Supplier(Aggregate):
    name = String(referenced_as="company")


d.register(Supplier)


if __name__ == "__main__":
    d.init(traverse=False)
