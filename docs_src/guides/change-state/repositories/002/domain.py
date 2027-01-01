# --8<-- [start:default]
from protean import Aggregate, Domain
from protean.fields import auto, field

domain = Domain()


type PersonId = str


class Person(Aggregate):
    person_id: PersonId = auto(identifier=True)
    name: str = field(max_length=50)
    email: str = field(max_length=254)


# --8<-- [end:default]

domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        print(domain.repository_for(Person))
