# --8<-- [start:default]
from protean import Aggregate, Domain
from protean.fields import String

domain = Domain()


class Person(Aggregate):
    name: String(required=True, max_length=50)
    email: String(required=True, max_length=254)


# --8<-- [end:default]

domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        print(domain.repository_for(Person))
