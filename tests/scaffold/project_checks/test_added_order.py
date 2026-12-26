"""Checks for the ``Order`` slice that ``protean add`` writes into a project.

``tests/scaffold/test_slice_identity.py`` sets the project's identity type and runs
these checks there.
"""

import uuid

from scaffolded.domain import scaffolded
from scaffolded.order.aggregate import Order
from scaffolded.order.commands import CreateOrder
from scaffolded.order.projection import OrderSummary

_PYTHON_TYPES = {"string": str, "integer": int, "uuid": uuid.UUID}


def test_the_command_returns_the_identity_in_the_configured_type() -> None:
    order_id = scaffolded.process(CreateOrder(name="a name"), asynchronous=False)

    assert type(order_id) is _PYTHON_TYPES[scaffolded.config["identity_type"]]
    assert scaffolded.repository_for(Order).get(order_id).order_id == order_id


def test_the_projection_is_keyed_on_the_same_identity() -> None:
    order_id = scaffolded.process(CreateOrder(name="a name"), asynchronous=False)

    assert scaffolded.repository_for(OrderSummary).get(order_id).order_id == order_id
