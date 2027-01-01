from protean import Aggregate, Domain
from protean.fields import auto, field

domain = Domain()


type PersonId = str


class Person(Aggregate):
    person_id: PersonId = auto(identifier=True)
    name: str = field(max_length=50)
    email: str = field(max_length=254)


# --8<-- [start:repository_for]
domain.init()

with domain.domain_context():
    repo = domain.repository_for(Person)
    repo.add(Person(person_id="42", name="John Doe", email="john.doe@example.com"))

    person = repo.get("42")
# --8<-- [end:repository_for]

# --8<-- [start:dao_delete]
repo = domain.repository_for(Person)
repo._dao.delete(person)
# --8<-- [end:dao_delete]
