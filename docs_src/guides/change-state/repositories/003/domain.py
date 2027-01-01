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


# --8<-- [start:custom_queries]
from protean.utils.query import Q


class PersonRepository(Repository, part_of=Person):
    def adults_in_country(self, country_code: str) -> list:
        return self.find(Q(age__gte=18, country=country_code)).items

    def find_by_email(self, email: str) -> Person:
        return self.find_by(email=email)

    def has_adults(self) -> bool:
        return self.exists(Q(age__gte=18))


# --8<-- [end:custom_queries]


# --8<-- [start:errors]
from protean.exceptions import ObjectNotFoundError, TooManyObjectsError


def get_person(person_id: PersonId) -> Person | None:
    repo = domain.repository_for(Person)

    # Raises ObjectNotFoundError if no aggregate matches the identity
    try:
        return repo.get(person_id)
    except ObjectNotFoundError:
        return None


def find_person(email: str) -> Person | None:
    repo = domain.repository_for(Person)

    # Raises ObjectNotFoundError if no match, TooManyObjectsError if multiple
    try:
        return repo.find_by(email=email)
    except ObjectNotFoundError:
        return None
    except TooManyObjectsError as exc:
        raise ValueError(f"More than one person uses {email}") from exc


# --8<-- [end:errors]


# --8<-- [start:exists]
def check_email_is_free(email: str) -> None:
    repo = domain.repository_for(Person)

    if repo.exists(Q(email=email)):
        raise ValueError("Email already taken")


# --8<-- [end:exists]


# --8<-- [start:get_or_none]
def referrer_name(referred_by: str) -> str:
    repo = domain.repository_for(Person)

    # Returns None instead of raising ObjectNotFoundError
    person = repo.get_or_none(referred_by)
    if person is None:
        return "nobody"
    return person.name


# --8<-- [end:get_or_none]

domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        print(get_person("nonexistent-id"))  # None
        print(referrer_name("nonexistent-id"))  # nobody
