from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Person(Aggregate):
    name: str = field(max_length=50)
    country: str | None = field(max_length=2, default=None)


domain.init()

context = domain.domain_context()
context.push()

repository = domain.repository_for(Person)
repository.add(Person(name="Ann", country="US"))
repository.add(Person(name="Bob", country="CA"))
repository.add(Person(name="Cy"))

outside_us = repository.query.exclude(country="US").all().items

# --8<-- [start:with_a_value]
query = repository.query.exclude(country="US")
people = query.filter(country__isnull=False).all().items
# --8<-- [end:with_a_value]

context.pop()
