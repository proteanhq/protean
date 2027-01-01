"""Each example persists its aggregates when it loads."""

import pytest

from tests.docs.support import load_example

pytestmark = pytest.mark.no_test_domain


def test_add_persists_the_person_with_the_shown_values():
    module = load_example("guides/change-state/001/domain.py")

    with module.domain.domain_context():
        person = module.domain.repository_for(module.Person).get("1")

        assert person.to_dict() == {
            "name": "John Doe",
            "email": "john.doe@localhost",
            "person_id": "1",
            "_version": 0,
        }


@pytest.fixture
def versions():
    return load_example("guides/change-state/persist-aggregates/001/domain.py")


def test_version_1_add_without_a_unit_of_work_persists(versions):
    with versions.domain.domain_context():
        person = versions.domain.repository_for(versions.Person).get("1")

        assert person.name == "John Doe"
        assert person.email == "john.doe@localhost"


def test_version_2_add_inside_a_unit_of_work_persists(versions):
    with versions.domain.domain_context():
        person = versions.domain.repository_for(versions.Person).get("2")

        assert person.name == "Jane Doe"
        assert person.email == "jane.doe@localhost"


@pytest.fixture
def events():
    module = load_example("guides/change-state/003/domain.py")
    return module


def test_publish_raises_post_published(events):
    with events.domain.domain_context():
        post = events.Post(title="Events in Aggregates", body="Lorem ipsum")
        post.publish()

        assert post.published is True
        assert len(post._events) == 1
        event = post._events[0]
        assert isinstance(event, events.PostPublished)
        assert event.post_id == post.post_id
        assert event.body == "Lorem ipsum"


def test_add_publishes_the_events_and_clears_them(events):
    with events.domain.domain_context():
        post = events.Post(title="Events in Aggregates", body="Lorem ipsum")
        post.publish()
        assert len(post._events) == 1

        events.domain.repository_for(events.Post).add(post)

        assert post._events == []
        stored = events.domain.event_store.read(
            f"{post.meta_.stream_category}-{post.post_id}"
        )
        assert [message.metadata.headers.type for message in stored] == [
            events.PostPublished.__type__
        ]


def test_adding_a_changed_post_again_updates_it(events):
    with events.domain.domain_context():
        repo = events.domain.repository_for(events.Post)
        post = events.Post(
            post_id="1", title="Events in Aggregates", body="Lorem ipsum"
        )
        repo.add(post)

        post.title = "(Updated Title) Events in Entities"
        repo.add(post)

        assert repo.get("1").to_dict() == {
            "title": "(Updated Title) Events in Entities",
            "body": "Lorem ipsum",
            "published": False,
            "post_id": "1",
            "_version": 1,
        }
