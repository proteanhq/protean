from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from protean.exceptions import ValidationError
from protean.fields import Identifier, auto
from protean.utils.reflection import declared_fields
from tests.docs.support import load_example
from tests.shared import FrozenClock

pytestmark = pytest.mark.no_test_domain


def test_string_name_accepts_a_valid_length_and_rejects_out_of_bounds():
    example = load_example(
        "guides/domain-definition/fields/simple-fields/001/domain.py"
    )

    with example.domain.domain_context():
        person = example.Person(name="John Doe")
        with pytest.raises(ValidationError) as short:
            example.Person(name="J")
        with pytest.raises(ValidationError) as long:
            example.Person(name="x" * 51)
        with pytest.raises(ValidationError) as missing:
            example.Person()

    assert person.name == "John Doe"
    assert "name" in short.value.messages
    assert "name" in long.value.messages
    assert missing.value.messages == {"name": ["is required"]}


def test_string_name_is_sanitized_because_the_example_opts_in():
    example = load_example(
        "guides/domain-definition/fields/simple-fields/001/domain.py"
    )

    with example.domain.domain_context():
        person = example.Person(name="Tom & Jerry")

    assert person.name == "Tom &amp; Jerry"


def test_person_gets_an_auto_id_by_default():
    example = load_example(
        "guides/domain-definition/fields/simple-fields/001/domain.py"
    )

    with example.domain.domain_context():
        person = example.Person(name="John Doe")

    assert list(declared_fields(example.Person)) == ["name", "id"]
    assert declared_fields(example.Person)["id"].identifier is True
    assert person.id


def test_text_content_is_required():
    example = load_example(
        "guides/domain-definition/fields/simple-fields/002/domain.py"
    )

    with example.domain.domain_context():
        book = example.Book(title="Dune", content="A long story. " * 100)
        with pytest.raises(ValidationError) as exc:
            example.Book(title="Dune")

    assert len(book.content) == 1400
    assert exc.value.messages == {"content": ["is required"]}


def test_integer_age_accepts_a_number_and_rejects_text():
    example = load_example(
        "guides/domain-definition/fields/simple-fields/003/domain.py"
    )

    with example.domain.domain_context():
        person = example.Person(name="John", age=42)
        with pytest.raises(ValidationError) as exc:
            example.Person(name="John", age="abc")

    assert person.age == 42
    assert "age" in exc.value.messages


def test_float_balance_defaults_to_zero_and_rejects_text():
    example = load_example(
        "guides/domain-definition/fields/simple-fields/004/domain.py"
    )

    with example.domain.domain_context():
        account = example.Account(name="Savings")
        with pytest.raises(ValidationError) as exc:
            example.Account(name="Savings", balance="abc")

    assert account.balance == 0.0
    assert "balance" in exc.value.messages


def test_decimal_price_keeps_exact_digits_and_rejects_bad_values():
    example = load_example(
        "guides/domain-definition/fields/simple-fields/009/domain.py"
    )

    with example.domain.domain_context():
        product = example.Product(price="19.99")
        with pytest.raises(ValidationError) as negative:
            example.Product(price="-1")
        with pytest.raises(ValidationError) as too_precise:
            example.Product(price="1.23456")

    assert product.price == Decimal("19.99")
    assert product.to_dict()["price"] == "19.99"
    assert "price" in negative.value.messages
    assert "price" in too_precise.value.messages


def test_date_defaults_to_today_parses_strings_and_rejects_bad_dates():
    example = load_example(
        "guides/domain-definition/fields/simple-fields/005/domain.py"
    )

    with example.domain.domain_context():
        today_post = example.Post(title="It")
        post = example.Post(title="Foo", published_on="2020-01-01")
        with pytest.raises(ValidationError) as exc:
            example.Post(title="Foo", published_on="2019-02-29")

    assert isinstance(today_post.published_on, date)
    assert post.published_on == date(2020, 1, 1)
    assert post.to_dict()["published_on"] == "2020-01-01"
    assert "published_on" in exc.value.messages


def test_datetime_defaults_to_an_aware_now_and_rejects_text():
    example = load_example(
        "guides/domain-definition/fields/simple-fields/006/domain.py"
    )

    with example.domain.domain_context():
        post = example.Post(title="It")
        with pytest.raises(ValidationError) as exc:
            example.Post(title="It", created_at="not a time")

    assert isinstance(post.created_at, datetime)
    assert post.created_at.tzinfo is not None
    assert "created_at" in exc.value.messages


def test_timestamp_fields_are_set_when_built_and_updated_at_on_save():
    example = load_example(
        "guides/domain-definition/fields/simple-fields/010/domain.py"
    )

    with example.domain.domain_context():
        article = example.Article(title="Draft")
        assert article.created_at is not None
        assert article.updated_at is not None
        built_at = article.created_at

        repo = example.domain.repository_for(example.Article)
        repo.add(article)
        saved = repo.get(article.id)
        assert saved.created_at == built_at
        first_created, first_updated = saved.created_at, saved.updated_at

        saved.title = "Final"
        repo.add(saved)
        updated = repo.get(article.id)

    assert updated.title == "Final"
    assert updated.created_at == first_created
    assert updated.updated_at > first_updated


def test_boolean_subscribed_defaults_to_false_and_rejects_text():
    example = load_example(
        "guides/domain-definition/fields/simple-fields/007/domain.py"
    )

    with example.domain.domain_context():
        user = example.User(name="John Doe")
        with pytest.raises(ValidationError) as exc:
            example.User(name="John Doe", subscribed="maybe")

    assert user.subscribed is False
    assert "subscribed" in exc.value.messages


def test_identifier_user_id_is_the_identity():
    example = load_example(
        "guides/domain-definition/fields/simple-fields/008/domain.py"
    )

    with example.domain.domain_context():
        user = example.User(user_id=1, name="John Doe")

    assert declared_fields(example.User)["user_id"].identifier is True
    assert "id" not in declared_fields(example.User)
    assert user.subscribed is False


def test_auto_field_holds_an_int_under_integer_identity_type():
    example = load_example(
        "guides/domain-definition/fields/simple-fields/008/domain.py"
    )

    with example.domain.domain_context():
        user = example.User(user_id=1, name="John Doe")

    assert user.to_dict() == {
        "user_id": 1,
        "name": "John Doe",
        "subscribed": False,
        "_version": -1,
    }


def test_identifier_takes_no_identity_type_argument():
    with pytest.raises(TypeError):
        Identifier(identity_type="foo")


def test_status_defaults_to_draft_and_rejects_an_unknown_value():
    example = load_example(
        "guides/domain-definition/fields/simple-fields/011/domain.py"
    )

    with example.domain.domain_context():
        order = example.Order()
        order.status = "SHIPPED"  # With no transitions, any listed value is valid.
        with pytest.raises(ValidationError) as exc:
            order.status = "LOST"
        fresh = example.Order()

    assert fresh.status is example.OrderStatus.DRAFT
    assert order.status is example.OrderStatus.SHIPPED
    assert "status" in exc.value.messages


def test_status_transitions_allow_listed_moves_and_reject_others():
    example = load_example(
        "guides/domain-definition/fields/simple-fields/012/domain.py"
    )

    with example.domain.domain_context():
        order = example.Order()
        order.status = "PLACED"
        with pytest.raises(ValidationError) as exc:
            order.status = "SHIPPED"
        order.status = "CANCELLED"
        with pytest.raises(ValidationError) as terminal:
            order.status = "DRAFT"

    assert exc.value.messages == {
        "status": [
            (
                "Invalid status transition from 'PLACED' to 'SHIPPED'. "
                "Allowed transitions: CONFIRMED, CANCELLED"
            )
        ]
    }
    assert "status" in terminal.value.messages


def test_can_transition_to_reports_without_raising():
    example = load_example(
        "guides/domain-definition/fields/simple-fields/012/domain.py"
    )

    assert example.order.status is example.OrderStatus.PLACED
    assert (
        example.order.can_transition_to("status", example.OrderStatus.SHIPPED) is False
    )
    assert (
        example.order.can_transition_to("status", example.OrderStatus.CONFIRMED) is True
    )


def test_timestamp_fills_both_roles_at_construction_and_refreshes_save():
    example = load_example(
        "guides/domain-definition/fields/simple-fields/013/domain.py"
    )
    built_at = datetime(2026, 3, 1, 9, 30, tzinfo=UTC)
    saved_at = built_at + timedelta(hours=1)

    with example.domain.domain_context():
        example.domain.clock = FrozenClock(built_at)
        order = example.Order(customer="Ana")
        assert order.placed_at == built_at
        assert order.updated_at == built_at

        example.domain.clock = FrozenClock(saved_at)
        example.domain.repository_for(example.Order).add(order)
        stored = example.domain.repository_for(example.Order).get(order.id)

    assert stored.placed_at == built_at
    assert stored.updated_at == saved_at


@pytest.mark.parametrize("option", ["default", "default_factory"])
def test_auto_rejects_a_default(option):
    with pytest.raises(TypeError, match="takes neither `default` nor"):
        auto(**{option: str})
