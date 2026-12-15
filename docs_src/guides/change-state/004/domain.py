# --8<-- [start:full]
from protean import Aggregate, Domain, Repository
from protean.fields import Integer, String

domain = Domain()


class Person(Aggregate):
    name: String(required=True, max_length=50)
    email: String(required=True, max_length=254)
    age: Integer(default=21)


class CustomPersonRepository(Repository, part_of=Person):  # (1)
    def find_by_email(self, email: str) -> Person:
        return self.find_by(email=email)


# --8<-- [end:full]

domain.init()
