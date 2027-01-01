# --8<-- [start:reporting]
from protean import Aggregate, Domain, Repository
from protean.fields import field

domain = Domain(
    config={
        "databases": {
            "default": {"provider": "memory"},
            "reporting": {"provider": "memory"},
        }
    }
)


class Person(Aggregate, database="reporting"):
    name: str = field(max_length=50)
    active: bool = True


class PersonReportingRepository(Repository, part_of=Person, database_type="memory"):
    def active_users_summary(self) -> list:
        return self.query.filter(active=True).all().items


# --8<-- [end:reporting]

from typing import cast

domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        repo = cast(PersonReportingRepository, domain.repository_for(Person))
        repo.add(Person(name="John Doe"))
        repo.add(Person(name="Jane Doe", active=False))
        print([person.name for person in repo.active_users_summary()])
