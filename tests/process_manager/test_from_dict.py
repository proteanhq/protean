import pytest

from protean import ProcessManager
from protean.exceptions import ValidationError
from protean.fields import Identifier, String
from protean.utils.mixins import handle

from .elements import Order, OrderPlaced


class NamedPM(ProcessManager, stream_categories=["test::order"]):
    order_id: Identifier()
    name: String(required=True)

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_order_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(OrderPlaced, part_of=Order)
    test_domain.register(NamedPM)
    test_domain.init(traverse=False)


def test_builds_process_manager():
    pm = NamedPM.from_dict({"name": "a"})

    assert isinstance(pm, NamedPM)
    assert pm.name == "a"


def test_reports_missing_required_field():
    with pytest.raises(ValidationError) as exc:
        NamedPM.from_dict({})

    assert exc.value.messages == {"name": ["is required"]}


def test_refuses_underscore_key():
    with pytest.raises(ValidationError) as exc:
        NamedPM.from_dict({"name": "a", "_is_complete": True})

    assert list(exc.value.messages) == ["_is_complete"]


@pytest.mark.parametrize("data", [[], "name", None])
def test_refuses_input_that_is_not_a_dict(data):
    with pytest.raises(TypeError) as exc:
        NamedPM.from_dict(data)

    assert str(exc.value) == (
        f"NamedPM.from_dict() takes a dict, but received {type(data).__name__}."
    )
