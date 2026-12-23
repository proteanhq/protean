"""Saving an aggregate after child changes that once made the save raise.

A child that was never stored has no record, so the save writes no delete for it.
A stored child that was replaced or removed is deleted once.
"""

import pytest

from protean import Aggregate, Entity
from protean.fields import Auto, HasOne, String

from .child_entities import Comment, Post, PostMeta


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Post)
    test_domain.register(PostMeta)
    test_domain.register(Comment)
    test_domain.init(traverse=False)


def _stored_metas(test_domain, post):
    return (
        test_domain.repository_for(PostMeta)
        ._dao.query.filter(post_id=post.id)
        .all()
        .items
    )


def _stored_comments(test_domain, post):
    return (
        test_domain.repository_for(Comment)
        ._dao.query.filter(post_id=post.id)
        .all()
        .items
    )


def _new_post(**kwargs):
    return Post(title="Test", slug="test", content="Hello", **kwargs)


class TestReplacingAHasOneChildBeforeTheFirstSave:
    def test_the_save_stores_only_the_second_child(self, test_domain):
        post = _new_post(post_meta=PostMeta(likes=1))
        second = PostMeta(likes=2)
        post.post_meta = second

        test_domain.repository_for(Post).add(post)

        stored = _stored_metas(test_domain, post)
        assert [(meta.id, meta.likes) for meta in stored] == [(second.id, 2)]

    def test_assigning_the_same_child_back_stores_it(self, test_domain):
        meta = PostMeta(likes=1)
        post = _new_post(post_meta=meta)
        post.post_meta = meta

        test_domain.repository_for(Post).add(post)

        stored = _stored_metas(test_domain, post)
        assert [(m.id, m.likes) for m in stored] == [(meta.id, 1)]

    def test_assigning_none_stores_no_child(self, test_domain):
        post = _new_post(post_meta=PostMeta(likes=1))
        post.post_meta = None

        test_domain.repository_for(Post).add(post)

        assert _stored_metas(test_domain, post) == []
        assert test_domain.repository_for(Post).get(post.id).post_meta is None

    def test_replacing_again_after_a_save_deletes_the_stored_child(self, test_domain):
        post_repo = test_domain.repository_for(Post)
        post = _new_post(post_meta=PostMeta(likes=1))
        post_repo.add(post)

        latest = PostMeta(likes=3)
        post.post_meta = PostMeta(likes=2)
        post.post_meta = latest
        post_repo.add(post)

        stored = _stored_metas(test_domain, post)
        assert [(meta.id, meta.likes) for meta in stored] == [(latest.id, 3)]


class TestReplacingAStoredHasOneChildTwice:
    @pytest.fixture
    def stored_post(self, test_domain):
        post = _new_post(post_meta=PostMeta(likes=1))
        return test_domain.repository_for(Post).add(post)

    def test_the_save_deletes_the_stored_child_and_stores_the_last(
        self, test_domain, stored_post
    ):
        post_repo = test_domain.repository_for(Post)
        post = post_repo.get(stored_post.id)
        first_id = post.post_meta.id

        post.post_meta = PostMeta(likes=2)
        latest = PostMeta(likes=3)
        post.post_meta = latest
        post_repo.add(post)

        stored = _stored_metas(test_domain, post)
        assert [(meta.id, meta.likes) for meta in stored] == [(latest.id, 3)]
        assert first_id != latest.id

    def test_assigning_the_stored_child_back_keeps_it_stored(
        self, test_domain, stored_post
    ):
        post_repo = test_domain.repository_for(Post)
        post = post_repo.get(stored_post.id)
        first = post.post_meta

        post.post_meta = PostMeta(likes=2)
        post.post_meta = first
        post_repo.add(post)
        # A second save writes any change the first save left pending.
        post_repo.add(post)

        stored = _stored_metas(test_domain, post)
        assert [(meta.id, meta.likes) for meta in stored] == [(first.id, 1)]

    def test_assigning_the_unchanged_loaded_child_back_records_no_change(
        self, test_domain, stored_post
    ):
        post = test_domain.repository_for(Post).get(stored_post.id)
        meta = post.post_meta

        post.post_meta = meta

        assert meta.state_.is_changed is False
        assert post._temp_cache["post_meta"].change is None
        assert post._temp_cache["post_meta"].old_value is None
        assert post.state_.is_changed is True

        test_domain.repository_for(Post).add(post)

        stored = _stored_metas(test_domain, post)
        assert [(stored_meta.id, stored_meta.likes) for stored_meta in stored] == [
            (meta.id, 1)
        ]
        assert test_domain.repository_for(Post).get(post.id)._version == 1

    def test_assigning_the_edited_loaded_child_back_records_an_update_and_no_delete(
        self, test_domain, stored_post
    ):
        post = test_domain.repository_for(Post).get(stored_post.id)
        meta = post.post_meta
        meta.likes = 2

        post.post_meta = meta

        assert post._temp_cache["post_meta"].change == "UPDATED"
        assert post._temp_cache["post_meta"].old_value is None

        test_domain.repository_for(Post).add(post)

        stored = _stored_metas(test_domain, post)
        assert [(stored_meta.id, stored_meta.likes) for stored_meta in stored] == [
            (meta.id, 2)
        ]


class TestRemovingAHasManyChildBeforeTheFirstSave:
    def test_the_save_stores_no_comment(self, test_domain):
        comment = Comment(content="First")
        post = _new_post(comments=[comment])
        post.remove_comments(comment)

        test_domain.repository_for(Post).add(post)

        assert _stored_comments(test_domain, post) == []
        assert test_domain.repository_for(Post).get(post.id).comments == []

    def test_the_save_stores_the_comments_that_stay(self, test_domain):
        removed = Comment(content="Removed")
        kept = Comment(content="Kept")
        post = _new_post(comments=[removed, kept])
        post.remove_comments(removed)

        test_domain.repository_for(Post).add(post)

        stored = _stored_comments(test_domain, post)
        assert [comment.id for comment in stored] == [kept.id]

    def test_removing_the_same_comment_twice_in_one_call_stores_no_comment(
        self, test_domain
    ):
        comment = Comment(content="First")
        post = _new_post(comments=[comment])
        post.remove_comments([comment, comment])

        test_domain.repository_for(Post).add(post)

        assert _stored_comments(test_domain, post) == []


class TestRemovingAnEditedStoredHasManyChild:
    def test_the_save_deletes_the_comment(self, test_domain):
        post_repo = test_domain.repository_for(Post)
        comment = Comment(content="First")
        post_repo.add(_new_post(comments=[comment]))
        post = post_repo.get(comment.post_id)

        loaded = post.comments[0]
        loaded.content = "Edited"
        post.add_comments(loaded)
        post.remove_comments(loaded)
        post_repo.add(post)

        assert _stored_comments(test_domain, post) == []


class Ticket(Aggregate):
    title: String(required=True)

    receipt = HasOne("Receipt")
    refund = HasOne("Refund")


class Receipt(Entity, part_of=Ticket):
    id = Auto(identifier=True)
    note: String()


class Refund(Entity, part_of=Ticket):
    number = Auto(identifier=True, default=None)
    note: String()


class TestAssigningAHasOneChildWithAnAutoIdentifier:
    @pytest.fixture(autouse=True)
    def register_ticket(self, test_domain):
        test_domain.register(Ticket)
        test_domain.register(Receipt)
        test_domain.register(Refund)
        test_domain.init(traverse=False)

    def test_the_save_stores_a_child_assigned_after_creation(self, test_domain):
        ticket = Ticket(title="Test")
        ticket.receipt = Receipt(note="Paid")

        test_domain.repository_for(Ticket).add(ticket)

        stored = (
            test_domain.repository_for(Receipt)
            ._dao.query.filter(ticket_id=ticket.id)
            .all()
            .items
        )
        assert [receipt.note for receipt in stored] == ["Paid"]

    def test_the_save_stores_a_child_assigned_before_it_has_an_identifier(
        self, test_domain
    ):
        ticket = Ticket(title="Test")
        refund = Refund(note="Returned")
        assert refund.number is None
        ticket.refund = refund
        refund.number = "R-1"

        test_domain.repository_for(Ticket).add(ticket)

        stored = test_domain.repository_for(Refund)._dao.query.all().items
        assert [(item.number, item.note) for item in stored] == [("R-1", "Returned")]
