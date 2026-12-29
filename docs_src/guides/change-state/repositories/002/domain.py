# --8<-- [start:default]
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Person(Aggregate):
    name: str = field(max_length=50)
    email: str = field(max_length=254)


# --8<-- [end:default]

domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        print(domain.repository_for(Person))
