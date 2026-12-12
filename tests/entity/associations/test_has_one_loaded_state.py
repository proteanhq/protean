"""A ``HasOne`` child loaded with its aggregate is unchanged (#2588)."""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.fields import HasOne, String


class Post(BaseAggregate):
    title = String(required=True)
    summary = HasOne("Summary")


class Summary(BaseEntity):
    text = String(required=True)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Post)
    test_domain.register(Summary, part_of=Post)
    test_domain.init(traverse=False)


@pytest.fixture
def stored_post(test_domain):
    post = Post(title="t", summary=Summary(text="s"))
    test_domain.repository_for(Post).add(post)
    return post


def test_a_loaded_summary_is_unchanged(test_domain, stored_post):
    loaded = test_domain.repository_for(Post).get(stored_post.id)

    assert loaded.summary is not None
    assert loaded.summary.state_.is_changed is False


def test_saving_a_loaded_post_with_no_change_keeps_the_version(
    test_domain, stored_post
):
    repo = test_domain.repository_for(Post)
    loaded = repo.get(stored_post.id)

    repo.add(loaded)

    assert repo.get(stored_post.id)._version == 0


def test_an_edit_to_the_loaded_summary_is_stored_and_advances_the_version(
    test_domain, stored_post
):
    repo = test_domain.repository_for(Post)
    loaded = repo.get(stored_post.id)
    loaded.summary.text = "new"

    repo.add(loaded)

    reloaded = repo.get(stored_post.id)
    assert reloaded.summary.text == "new"
    assert reloaded._version == 1


def test_saving_a_loaded_post_with_no_summary_keeps_the_version(test_domain):
    repo = test_domain.repository_for(Post)
    post = Post(title="t")
    repo.add(post)
    loaded = repo.get(post.id)

    assert loaded.summary is None

    repo.add(loaded)

    assert repo.get(post.id)._version == 0
