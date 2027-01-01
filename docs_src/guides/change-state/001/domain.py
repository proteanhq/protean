# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import auto, field

domain = Domain()


type PersonId = str


class Person(Aggregate):
    person_id: PersonId = auto(identifier=True)
    name: str = field(max_length=50)
    email: str = field(max_length=254)


domain.init()
with domain.domain_context():
    person = Person(
        person_id="1",  # (1)
        name="John Doe",
        email="john.doe@localhost",
    )
    domain.repository_for(Person).add(person)
# --8<-- [end:full]
