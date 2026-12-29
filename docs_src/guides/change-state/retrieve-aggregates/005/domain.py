from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


# --8<-- [start:index]
from protean import Index


class Customer(Aggregate, indexes=[Index("country", "age", desc=("age",))]):
    country: str | None = field(max_length=2, default=None)
    age: int | None = None


# --8<-- [end:index]

domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        repo = domain.repository_for(Customer)
        repo.add(Customer(country="US", age=30))
        repo.add(Customer(country="US", age=45))
        print([c.age for c in repo.query.filter(country="US").order_by("-age").all()])
