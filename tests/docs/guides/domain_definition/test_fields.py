from datetime import UTC, datetime
from decimal import Decimal

import pytest

from protean.exceptions import InvalidOperationError, ValidationError
from protean.utils.reflection import attributes, declared_fields
from tests.docs.support import load_example

pytestmark = pytest.mark.no_test_domain


def test_product_declares_its_fields_and_defaults_created_at_to_now():
    example = load_example("guides/domain-definition/fields/001/domain.py")

    before = datetime.now(UTC)
    with example.domain.domain_context():
        product = example.Product(name="Pen", price=1.5)
    after = datetime.now(UTC)

    assert product.name == "Pen"
    assert product.price == 1.5
    assert before <= product.created_at <= after


def test_product_rejects_a_negative_price():
    example = load_example("guides/domain-definition/fields/001/domain.py")

    with example.domain.domain_context(), pytest.raises(ValidationError) as exc:
        example.Product(name="Pen", price=-1)

    assert "price" in exc.value.messages


def test_order_uses_a_simple_a_container_and_an_association_field():
    example = load_example("guides/domain-definition/fields/002/domain.py")

    with example.domain.domain_context():
        order = example.Order(customer_name="Jane Doe", tags=["gift"])
        order.items.append(example.LineItem(product_name="Pen", quantity=2, price=1.5))

    assert isinstance(order.placed_at, datetime)
    assert order.tags == ["gift"]
    assert len(order.items) == 1
    assert order.items[0].product_name == "Pen"
    assert order.items[0].order_id == order.id


def test_customer_without_an_email_is_rejected():
    example = load_example("guides/domain-definition/fields/003/domain.py")

    with example.domain.domain_context(), pytest.raises(ValidationError) as exc:
        example.Customer(name="Jane Doe")

    assert exc.value.messages == {"email": ["is required"]}


def test_customer_with_an_email_is_accepted():
    example = load_example("guides/domain-definition/fields/003/domain.py")

    with example.domain.domain_context():
        customer = example.Customer(email="jane@example.com")

    assert customer.email == "jane@example.com"
    assert customer.name is None


def test_shopping_cart_fills_in_its_defaults():
    example = load_example("guides/domain-definition/fields/004/domain.py")

    before = datetime.now(UTC)
    with example.domain.domain_context():
        cart = example.ShoppingCart()
    after = datetime.now(UTC)

    assert cart.currency == "USD"
    assert before <= cart.created_at <= after


def test_listing_accepts_values_inside_its_constraints():
    example = load_example("guides/domain-definition/fields/005/domain.py")

    with example.domain.domain_context():
        listing = example.Listing(
            title="Bike", priority=5, discount=0.25, status="PUBLISHED"
        )

    assert listing.title == "Bike"
    assert listing.priority == 5
    assert listing.discount == 0.25
    assert listing.status == "PUBLISHED"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("title", "ab"),
        ("title", "x" * 201),
        ("priority", 0),
        ("priority", 6),
        ("discount", 1.5),
        ("status", "ARCHIVED"),
    ],
)
def test_listing_rejects_values_outside_its_constraints(field, value):
    example = load_example("guides/domain-definition/fields/005/domain.py")

    with example.domain.domain_context(), pytest.raises(ValidationError) as exc:
        example.Listing(**{field: value})

    assert field in exc.value.messages


def test_user_email_must_be_unique_when_saved():
    example = load_example("guides/domain-definition/fields/006/domain.py")

    with example.domain.domain_context():
        repo = example.domain.repository_for(example.User)
        repo.add(example.User(email="jane@example.com", name="Jane"))

        with pytest.raises(ValidationError) as exc:
            repo.add(example.User(email="jane@example.com", name="Other Jane"))

    assert "email" in exc.value.messages


def test_employee_accepts_an_email_in_the_allowed_domain():
    example = load_example("guides/domain-definition/fields/007/domain.py")

    with example.domain.domain_context():
        employee = example.Employee(email="jane@mydomain.com")
        unset = example.Employee()

    assert employee.email == "jane@mydomain.com"
    # An empty value skips the validators.
    assert unset.email is None


def test_employee_rejects_an_email_in_another_domain():
    example = load_example("guides/domain-definition/fields/007/domain.py")

    with example.domain.domain_context(), pytest.raises(ValidationError) as exc:
        example.Employee(email="jane@other.com")

    assert exc.value.messages == {"email": ["Email does not belong to mydomain.com"]}


def test_post_owns_its_comments():
    example = load_example("guides/domain-definition/fields/008/domain.py")

    with example.domain.domain_context():
        post = example.Post(title="Hello")
        post.comments.append(example.Comment(content="Nice post"))

    assert list(declared_fields(example.Post)) == ["title", "comments", "id"]
    assert len(post.comments) == 1
    assert post.comments[0].content == "Nice post"
    # The Reference back to Post adds a post_id shadow field on Comment.
    assert "post_id" in attributes(example.Comment)
    assert post.comments[0].post_id == post.id


def test_account_takes_a_money_instance_and_rejects_a_column_name():
    example = load_example("guides/domain-definition/fields/009/domain.py")

    with example.domain.domain_context():
        money = example.Money(currency="USD", amount=10.0)
        account = example.Account(owner="Jane", balance=money)
        with pytest.raises(ValidationError) as exc:
            example.Account(owner="Jane", balance_currency="USD")

    assert account.balance == money
    assert exc.value.messages == {
        "balance_currency": ["Pass balance=Money(...) instead"]
    }


def test_money_rejects_a_negative_amount():
    example = load_example("guides/domain-definition/fields/009/domain.py")

    with example.domain.domain_context(), pytest.raises(ValidationError) as exc:
        example.Money(currency="USD", amount=-1.0)

    assert "amount" in exc.value.messages


def test_person_name_is_persisted_as_full_name():
    example = load_example("guides/domain-definition/fields/010/domain.py")

    with example.domain.domain_context():
        repo = example.domain.repository_for(example.Person)
        person = example.Person(name="Jane Doe", email="jane@example.com")
        repo.add(person)
        loaded = repo.get(person.id)

    assert loaded.name == "Jane Doe"
    assert repo._database_model.stored_names()["name"] == "full_name"


def test_customer_and_supplier_share_the_email_type():
    example = load_example("guides/domain-definition/fields/011/domain.py")

    with example.domain.domain_context():
        customer = example.Customer(email="ann@example.com")
        with pytest.raises(ValidationError) as exc:
            example.Supplier(contact_email="a" * 255)

    assert customer.billing_email is None
    assert declared_fields(example.Customer)["email"].max_length == 254
    assert declared_fields(example.Supplier)["contact_email"].unique is True
    assert "contact_email" in exc.value.messages


def test_check_reports_the_deprecated_field_at_info_level():
    example = load_example("guides/domain-definition/fields/012/domain.py")

    with example.domain.domain_context():
        customer = example.Customer(email="jane@example.com", fax="555-0100")
        customer.fax = "555-0101"
    assert customer.fax == "555-0101"

    findings = [
        finding
        for finding in example.domain.check()["diagnostics"]
        if finding["code"] == "DEPRECATED_FIELD"
    ]

    assert [(f["level"], f["field"], f["message"]) for f in findings] == [
        (
            "info",
            "fax",
            (
                "Field `Customer.fax` is deprecated since v2.1, "
                "scheduled for removal in v2.3"
            ),
        )
    ]


def test_the_order_total_follows_its_items_and_can_be_queried():
    example = load_example("guides/domain-definition/fields/013/domain.py")

    with example.domain.domain_context():
        pens = example.OrderItem(price=Decimal(5), quantity=2)
        order = example.Order(customer="Ann", items=[pens])
        assert order.total == Decimal(10)

        order.items.append(example.OrderItem(price=Decimal("7.50"), quantity=1))
        assert order.total == Decimal("17.50")
        assert order.to_dict()["total"] == "17.50"

        repo = example.domain.repository_for(example.Order)
        repo.add(order)
        [found] = repo.query.filter(total__gt=17).all().items
        assert found.id == order.id

        with pytest.raises(ValidationError) as refused:
            example.Order(customer="Ann", total=10)
        with pytest.raises(InvalidOperationError, match="total"):
            order.total = 10

        assert example.Order(customer="Bo").total == Decimal(0)

    assert "total" in refused.value.messages


def test_an_optional_nickname_accepts_none_and_refuses_an_empty_string():
    example = load_example("guides/domain-definition/fields/014/domain.py")

    with example.domain.domain_context():
        assert example.Customer(name="Jane Doe").nickname is None
        assert example.Customer(name="Jane Doe", nickname=None).nickname is None
        with pytest.raises(ValidationError) as exc:
            example.Customer(name="Jane Doe", nickname="")

    assert exc.value.messages == {
        "nickname": ["String should have at least 1 character"]
    }
