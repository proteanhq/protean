import pytest

from protean.utils.reflection import attributes, declared_fields
from tests.docs.support import load_example

pytestmark = pytest.mark.no_test_domain


def test_has_one_author_is_linked_to_its_book_and_persisted_with_it():
    example = load_example(
        "guides/domain-definition/fields/association-fields/001/domain.py"
    )

    with example.domain.domain_context():
        book = example.Book(
            title="The Great Gatsby",
            author=example.Author(name="F. Scott Fitzgerald"),
        )
        repo = example.domain.repository_for(example.Book)
        repo.add(book)
        stored = repo.get(book.id)

    assert book.author.book_id == book.id
    assert stored.author.name == "F. Scott Fitzgerald"
    assert stored.author.book_id == book.id


def test_has_one_adds_a_book_reference_and_a_book_id_shadow_field():
    example = load_example(
        "guides/domain-definition/fields/association-fields/001/domain.py"
    )

    assert list(declared_fields(example.Author)) == ["name", "id", "book"]
    assert list(attributes(example.Author)) == ["name", "id", "book_id"]


def test_appending_a_comment_links_it_to_the_post():
    example = load_example(
        "guides/domain-definition/fields/association-fields/002/domain.py"
    )

    with example.domain.domain_context():
        post = example.Post(
            title="Foo",
            comments=[example.Comment(content="Bar"), example.Comment(content="Baz")],
        )
        post.comments.append(example.Comment(content="Qux"))

    assert [comment.content for comment in post.comments] == ["Bar", "Baz", "Qux"]
    assert all(comment.post_id == post.id for comment in post.comments)


def test_removing_a_comment_drops_it():
    example = load_example(
        "guides/domain-definition/fields/association-fields/002/domain.py"
    )

    with example.domain.domain_context():
        bar = example.Comment(content="Bar")
        post = example.Post(title="Foo", comments=[bar, example.Comment(content="Baz")])
        post.comments.remove(bar)

    assert [comment.content for comment in post.comments] == ["Baz"]


def test_a_comprehension_finds_the_matching_comments():
    example = load_example(
        "guides/domain-definition/fields/association-fields/002/domain.py"
    )

    with example.domain.domain_context():
        post = example.Post(
            title="Foo",
            comments=[
                example.Comment(content="Bar", rating=2.5),
                example.Comment(content="Baz", rating=5),
                example.Comment(content="Baz", rating=4),
            ],
        )
        matches = [c for c in post.comments if c.content == "Bar" and c.rating == 2.5]

    assert len(matches) == 1
    assert matches[0].to_dict() == {
        "content": "Bar",
        "rating": 2.5,
        "id": matches[0].id,
    }


def test_explicit_reference_holds_the_post_id():
    example = load_example(
        "guides/domain-definition/fields/association-fields/003/domain.py"
    )

    with example.domain.domain_context():
        post = example.Post(title="Foo")
        post.comments.append(example.Comment(content="Bar"))

    assert list(attributes(example.Comment)) == ["content", "id", "post_id"]
    assert len(post.comments) == 1
    assert post.comments[0].post_id == post.id


def test_referenced_as_and_via_store_the_order_id_in_order_number():
    example = load_example(
        "guides/domain-definition/fields/association-fields/004/domain.py"
    )

    with example.domain.domain_context():
        order = example.Order()
        order.items.append(example.OrderItem(quantity=2))
        repo = example.domain.repository_for(example.Order)
        repo.add(order)
        stored = repo.get(order.id)

    assert list(attributes(example.OrderItem)) == ["quantity", "id", "order_number"]
    assert len(stored.items) == 1
    assert stored.items[0].quantity == 2
    assert stored.items[0].order_number == order.id


def test_via_stores_the_product_id_in_product_sku():
    example = load_example(
        "guides/domain-definition/fields/association-fields/005/domain.py"
    )

    with example.domain.domain_context():
        product = example.Product(name="Lamp")
        product.reviews.append(example.Review(content="Bright"))
        repo = example.domain.repository_for(example.Product)
        repo.add(product)
        stored = repo.get(product.id)

    assert list(attributes(example.Review)) == [
        "content",
        "id",
        "product_sku",
    ]
    assert len(stored.reviews) == 1
    assert stored.reviews[0].content == "Bright"
    assert stored.reviews[0].product_sku == product.id
