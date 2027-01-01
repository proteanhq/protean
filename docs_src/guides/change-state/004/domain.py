# --8<-- [start:full]
from protean import Aggregate, Domain, Repository
from protean.fields import auto, field

domain = Domain()


type PersonId = str


class Person(Aggregate):
    person_id: PersonId = auto(identifier=True)
    name: str = field(max_length=50)
    email: str = field(max_length=254)
    age: int = 21


class CustomPersonRepository(Repository, part_of=Person):  # (1)
    def find_by_email(self, email: str) -> Person:
        return self.find_by(email=email)


# --8<-- [end:full]

domain.init()
