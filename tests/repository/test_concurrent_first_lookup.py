"""``repository_for()`` when two threads look up one aggregate for the first time."""

import threading

from protean import Aggregate
from protean.fields import String


class Parcel(Aggregate):
    label: String()


def test_a_lookup_while_another_thread_builds_the_repository(test_domain, monkeypatch):
    test_domain.register(Parcel)
    test_domain.init(traverse=False)
    databases = test_domain.databases
    construct = databases._construct_repository
    found = []

    def look_up():
        with test_domain.domain_context():
            found.append(test_domain.repository_for(Parcel))

    def construct_after_another_lookup(part_of):
        monkeypatch.setattr(databases, "_construct_repository", construct)
        other = threading.Thread(target=look_up)
        other.start()
        other.join(timeout=10)
        return construct(part_of)

    monkeypatch.setattr(
        databases, "_construct_repository", construct_after_another_lookup
    )
    look_up()

    assert [repository.meta_.part_of for repository in found] == [Parcel, Parcel]
