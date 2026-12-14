import pytest

from protean.exceptions import ValidationError
from tests.docs.support import load_example

pytestmark = pytest.mark.no_test_domain


@pytest.fixture
def field_form():
    example = load_example("guides/domain-behavior/status-transitions/006.py")
    example.domain.init(traverse=False)
    with example.domain.domain_context():
        yield example


def test_the_field_form_rejects_a_transition_outside_the_map(field_form):
    with pytest.raises(ValidationError) as exc:
        field_form.place_then_ship()

    assert exc.value.messages == {
        "status": [
            (
                "Invalid status transition from 'PLACED' to 'SHIPPED'. "
                "Allowed transitions: CONFIRMED, CANCELLED"
            )
        ]
    }


def test_the_field_form_holds_enum_members(field_form):
    order = field_form.Order()
    order.status = field_form.OrderStatus.PLACED

    assert order.status is field_form.OrderStatus.PLACED
