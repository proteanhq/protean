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
    country: str | None = field(max_length=2, default=None)


class PersonRepository(Repository, part_of=Person):  # (1)!
    def adults(self) -> list:  # (2)!
        """Find all adults."""
        return self.query.filter(age__gte=18).all().items

    def find_by_email(self, email: str) -> Person:
        """Find a person by email address."""
        return self.find_by(email=email)

    def by_country(self, country_code: str) -> list:
        """Find all people in a given country."""
        return self.query.filter(country=country_code).all().items


# --8<-- [end:full]

domain.init()
