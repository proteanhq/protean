import pytest

from protean.exceptions import ValidationError
from tests.docs.support import load_example

pytestmark = pytest.mark.no_test_domain


def test_custom_brand_parses_a_hex_string_into_a_color():
    example = load_example(
        "guides/domain-definition/fields/custom-fields/001/domain.py"
    )

    with example.domain.domain_context():
        palette = example.Palette(name="sky", brand="#3366ff")

    assert isinstance(palette.brand, example.Color)
    assert palette.brand == example.Color("#3366FF")
    assert palette.brand.hex == "#3366FF"


def test_custom_brand_passes_an_existing_color_through():
    example = load_example(
        "guides/domain-definition/fields/custom-fields/001/domain.py"
    )
    color = example.Color("#3366FF")

    with example.domain.domain_context():
        palette = example.Palette(name="sky", brand=color)

    assert palette.brand is color


def test_custom_brand_rejects_a_value_that_is_not_a_hex_color():
    example = load_example(
        "guides/domain-definition/fields/custom-fields/001/domain.py"
    )

    with example.domain.domain_context(), pytest.raises(ValidationError) as exc:
        example.Palette(name="sky", brand="not-a-color")

    assert "brand" in exc.value.messages


def test_custom_brand_round_trips_through_the_repository_and_filters():
    example = load_example(
        "guides/domain-definition/fields/custom-fields/001/domain.py"
    )

    with example.domain.domain_context():
        repo = example.domain.repository_for(example.Palette)
        palette = example.Palette(name="sky", brand="#3366ff")
        repo.add(palette)
        reloaded = repo.get(palette.id)
        by_color = repo.query.filter(brand=example.Color("#3366FF")).all().items
        by_string = repo.query.filter(brand="#3366FF").all().items

    assert reloaded.brand == example.Color("#3366FF")
    assert [p.id for p in by_color] == [palette.id]
    assert [p.id for p in by_string] == [palette.id]


def test_the_conformance_example_passes():
    example = load_example(
        "guides/domain-definition/fields/custom-fields/002/domain.py"
    )

    example.test_color_field_conformance()


def test_a_converted_coupon_round_trips_and_filters():
    example = load_example(
        "guides/domain-definition/fields/custom-fields/003/domain.py"
    )
    code = example.CouponCode("SPRING", 10)

    with example.domain.domain_context():
        repo = example.domain.repository_for(example.Order)
        order = example.Order(coupon="SPRING-10")
        repo.add(order)
        repo.add(example.Order())
        reloaded = repo.get(order.id)
        by_code = repo.query.filter(coupon=code).all().items
        by_text = repo.query.filter(coupon="SPRING-10").all().items

    assert order.coupon == code
    assert order.to_dict()["coupon"] == "SPRING-10"
    assert reloaded.coupon == code
    assert [o.id for o in by_code] == [order.id]
    assert [o.id for o in by_text] == [order.id]


def test_a_converted_coupon_refuses_text_its_converter_refuses():
    example = load_example(
        "guides/domain-definition/fields/custom-fields/003/domain.py"
    )

    with example.domain.domain_context(), pytest.raises(ValidationError) as exc:
        example.Order(coupon="SPRING")

    assert "'SPRING' is not a coupon code" in exc.value.messages["coupon"][0]


def test_a_shared_coupon_type_converts_each_item():
    example = load_example(
        "guides/domain-definition/fields/custom-fields/003/domain.py"
    )

    with example.domain.domain_context():
        customer = example.Customer(
            welcome_coupon="HELLO-5", unused_coupons=["SPRING-10"]
        )

    assert customer.welcome_coupon == example.CouponCode("HELLO", 5)
    assert customer.unused_coupons == [example.CouponCode("SPRING", 10)]
