# --8<-- [start:full]
from protean import Aggregate, Domain, Repository
from protean.fields import Integer, String

domain = Domain()


class Person(Aggregate):
    name: String(required=True, max_length=50)
    email: String(required=True, max_length=254)
    age: Integer(default=21)
    country: String(max_length=2)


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
