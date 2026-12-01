"""Persist and query a projection through its repository.

Usage:
    person = Person(person_id="1", first_name="John", last_name="Doe", age=25)
    domain.repository_for(Person).add(person)
    refreshed = domain.repository_for(Person).get("1")
"""

from protean import Domain
from protean.fields import Identifier, Integer, String

domain = Domain()


@domain.projection
class Person:
    """A person known to the system."""

    person_id: Identifier(identifier=True)
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50)
    age: Integer(default=21)


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        person = Person(person_id="1", first_name="John", last_name="Doe", age=25)
        print(f"State is new: {person.state_.is_new}")
        assert person.state_.is_new is True

        domain.repository_for(Person).add(person)

        refreshed = domain.repository_for(Person).get("1")
        print(f"Retrieved: {refreshed.first_name} {refreshed.last_name}")
        assert refreshed.first_name == "John"
        assert refreshed.age == 25

        refreshed.first_name = "Jane"
        domain.repository_for(Person).add(refreshed)

        updated = domain.repository_for(Person).get("1")
        print(f"Updated: {updated.first_name} {updated.last_name}")
        assert updated.first_name == "Jane"
        assert updated.last_name == "Doe"

        person2 = Person(person_id="2", first_name="Alice", last_name="Smith", age=30)
        domain.repository_for(Person).add(person2)

        all_people = domain.repository_for(Person).query.all()
        print(f"Total people: {len(all_people.items)}")
        assert len(all_people.items) == 2

        print("Projection persistence working correctly!")
