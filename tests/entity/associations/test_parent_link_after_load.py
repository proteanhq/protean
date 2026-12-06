"""A child loaded through its parent links to the loaded parent object."""

import pytest

from protean import invariant
from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.exceptions import ValidationError
from protean.fields import HasMany, HasOne, Integer, Reference, String
from protean.fields.association import _loading_children_of
from protean.utils.query import Q

seen_parents: list = []


class Post(BaseAggregate):
    title = String(required=True)
    max_comment_length = Integer(default=10)
    comments = HasMany("Comment")
    summary = HasOne("Summary")


class Comment(BaseEntity):
    text = String(required=True)

    @invariant.post
    def text_fits_the_post_limit(self):
        if self.post is not None and len(self.text) > self.post.max_comment_length:
            raise ValidationError({"text": ["too long for this post"]})


class Summary(BaseEntity):
    text = String(required=True)

    @invariant.post
    def text_fits_the_post_limit(self):
        if self.post is not None and len(self.text) > self.post.max_comment_length:
            raise ValidationError({"text": ["summary too long for this post"]})


class Board(BaseAggregate):
    name = String(required=True)
    pins = HasMany("Pin", via="parent_id")


class Pin(BaseEntity):
    label = String(required=True)
    parent = Reference("Board")


class Product(BaseAggregate):
    sku = String(identifier=True, max_length=20)
    reviews = HasMany("Review", via="reviewed_sku")
    manual = HasOne("Manual", via="manual_sku")


class Review(BaseEntity):
    content = String(required=True)
    reviewed_sku = String()


class Manual(BaseEntity):
    content = String(required=True)
    manual_sku = String()


class Order(BaseAggregate):
    number = String(required=True)
    lines = HasMany("Line")


class Line(BaseEntity):
    sku = String(required=True)
    parts = HasMany("Part")


class Part(BaseEntity):
    name = String(required=True)

    @invariant.post
    def record_the_parent_line(self):
        seen_parents.append(self.line)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Post)
    test_domain.register(Comment, part_of=Post)
    test_domain.register(Summary, part_of=Post)
    test_domain.register(Order)
    test_domain.register(Line, part_of=Order)
    test_domain.register(Part, part_of=Line)
    test_domain.register(Board)
    test_domain.register(Pin, part_of=Board)
    test_domain.register(Product)
    test_domain.register(Review, part_of=Product)
    test_domain.register(Manual, part_of=Product)
    test_domain.init(traverse=False)


@pytest.fixture(autouse=True)
def clear_seen_parents():
    seen_parents.clear()


@pytest.fixture
def stored_post(test_domain):
    post = Post(
        title="t",
        comments=[Comment(text="ok")],
        summary=Summary(text="short"),
    )
    test_domain.repository_for(Post).add(post)
    return post


@pytest.fixture
def loaded(test_domain, stored_post):
    return test_domain.repository_for(Post).get(stored_post.id)


def test_load_runs_a_child_invariant_that_reads_the_parent(test_domain, stored_post):
    loaded = test_domain.repository_for(Post).get(stored_post.id)

    assert loaded.id == stored_post.id
    assert [comment.text for comment in loaded.comments] == ["ok"]


def test_a_loaded_has_many_child_links_to_the_loaded_parent(loaded):
    assert loaded.comments[0].post is loaded


def test_a_loaded_has_one_child_links_to_the_loaded_parent(loaded):
    assert loaded.summary.post is loaded


def test_the_link_shows_unsaved_changes_of_the_parent(loaded):
    loaded.title = "changed, not saved"

    assert loaded.comments[0].post.title == "changed, not saved"


def test_reading_the_link_leaves_the_loaded_child_unchanged(loaded):
    comment = loaded.comments[0]
    assert comment.state_.is_changed is False

    assert comment.post is loaded
    assert comment.state_.is_changed is False


def test_a_loaded_grandchild_links_to_the_loaded_child(test_domain):
    order = Order(number="o-1", lines=[Line(sku="s-1", parts=[Part(name="p-1")])])
    test_domain.repository_for(Order).add(order)

    loaded = test_domain.repository_for(Order).get(order.id)

    line = loaded.lines[0]
    assert line.order is loaded
    assert line.parts[0].line is line


def test_a_grandchild_invariant_sees_the_loaded_line(test_domain):
    order = Order(number="o-1", lines=[Line(sku="s-1", parts=[Part(name="p-1")])])
    test_domain.repository_for(Order).add(order)
    seen_parents.clear()

    loaded = test_domain.repository_for(Order).get(order.id)

    assert seen_parents
    assert all(parent is loaded.lines[0] for parent in seen_parents)


def test_each_loaded_child_links_to_its_own_parent(test_domain):
    first = Post(title="first", comments=[Comment(text="a")])
    second = Post(title="second", comments=[Comment(text="b")])
    test_domain.repository_for(Post).add(first)
    test_domain.repository_for(Post).add(second)

    loaded_first = test_domain.repository_for(Post).get(first.id)
    loaded_second = test_domain.repository_for(Post).get(second.id)

    assert loaded_first.comments[0].post is loaded_first
    assert loaded_second.comments[0].post is loaded_second


def _set_stored_limit(test_domain, post_id, limit):
    # A write to the store skips the invariants a loaded post would run.
    dao = test_domain.repository_for(Post)._dao
    assert dao.update_all(Q(id=post_id), {"max_comment_length": limit}) == 1


def test_a_failing_child_invariant_raises_on_load(test_domain, stored_post):
    _set_stored_limit(test_domain, stored_post.id, 1)

    with pytest.raises(ValidationError) as exc:
        test_domain.repository_for(Post).get(stored_post.id)

    assert exc.value.messages == {"text": ["too long for this post"]}


def test_a_child_read_outside_a_parent_load_fetches_its_parent(
    test_domain, stored_post
):
    _set_stored_limit(test_domain, stored_post.id, 1)
    with pytest.raises(ValidationError):
        test_domain.repository_for(Post).get(stored_post.id)
    _set_stored_limit(test_domain, stored_post.id, 10)

    comment_id = stored_post.comments[0].id
    comment = test_domain.repository_for(Comment)._dao.get(comment_id)

    assert comment.post is not None
    assert comment.post is not stored_post
    assert comment.post.id == stored_post.id
    assert comment.post.title == "t"


def test_a_loaded_child_links_through_a_reference_named_apart_from_the_parent(
    test_domain,
):
    board = Board(name="b")
    test_domain.repository_for(Board).add(board)
    # The aggregate cannot attach a ``Pin`` itself, so the row is written directly.
    test_domain.repository_for(Pin)._dao.create(label="p", parent_id=board.id)

    loaded = test_domain.repository_for(Board).get(board.id)

    assert [pin.label for pin in loaded.pins] == ["p"]
    assert loaded.pins[0].parent is loaded


def test_a_loaded_child_with_a_via_attribute_links_to_the_loaded_parent(
    test_domain,
):
    product = Product(
        sku="sku-1", reviews=[Review(content="r")], manual=Manual(content="m")
    )
    test_domain.repository_for(Product).add(product)

    loaded = test_domain.repository_for(Product).get("sku-1")

    assert loaded.reviews[0].product is loaded
    assert loaded.manual.product is loaded


def test_a_new_identifier_on_a_loaded_child_drops_the_link(test_domain, loaded):
    other = Post(title="other")
    test_domain.repository_for(Post).add(other)
    comment = loaded.comments[0]

    comment.post_id = other.id

    assert comment.post is not loaded
    assert comment.post.id == other.id


class TestLoadingOwnerMatch:
    def test_a_child_of_another_owner_fetches_its_own_parent(
        self, test_domain, stored_post
    ):
        other = Post(title="other", comments=[Comment(text="b")])
        test_domain.repository_for(Post).add(other)

        with _loading_children_of(stored_post):
            comment = test_domain.repository_for(Comment)._dao.get(other.comments[0].id)
            assert comment.post is not stored_post
            assert comment.post.id == other.id

    def test_an_owner_of_another_class_with_the_same_identity_is_skipped(
        self, test_domain, stored_post
    ):
        order = Order(id=stored_post.id, number="o-1")

        with _loading_children_of(order):
            comment = test_domain.repository_for(Comment)._dao.get(
                stored_post.comments[0].id
            )
            assert comment.post is not order
            assert comment.post.id == stored_post.id

    def test_the_innermost_matching_owner_wins(self, test_domain, stored_post):
        outer = test_domain.repository_for(Post).get(stored_post.id)
        inner = test_domain.repository_for(Post).get(stored_post.id)

        with _loading_children_of(outer), _loading_children_of(inner):
            comment = test_domain.repository_for(Comment)._dao.get(
                stored_post.comments[0].id
            )
            assert comment.post is inner

    def test_an_unresolved_target_class_matches_no_owner(self, stored_post):
        unresolved = Reference("Post")

        with _loading_children_of(stored_post):
            assert unresolved._loading_owner(stored_post.id) is None
