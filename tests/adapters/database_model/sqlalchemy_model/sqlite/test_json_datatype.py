from datetime import datetime
from typing import Any

import pytest
from sqlalchemy import types as sa_types

from protean import Aggregate
from protean.fields import field
from protean.utils import _utcnow_func


class Event(Aggregate):
    name: str | None = field(max_length=255, default=None)
    created_at: datetime = field(default_factory=_utcnow_func)
    payload: dict[str, Any] | list[Any] = field(default_factory=dict)


@pytest.mark.sqlite
def test_json_data_type_association(test_domain):
    test_domain.register(Event)

    database_model_cls = test_domain.repository_for(Event)._database_model
    assert isinstance(
        database_model_cls.payload.property.columns[0].type, sa_types.JSON
    )


@pytest.mark.sqlite
def test_basic_array_data_type_operations(test_domain):
    test_domain.register(Event)

    database_model_cls = test_domain.repository_for(Event)._database_model

    event = Event(
        name="UserCreated", payload={"email": "john.doe@gmail.com", "password": "*****"}
    )
    event_model_obj = database_model_cls.from_entity(event)

    event_copy = database_model_cls.to_entity(event_model_obj)
    assert event_copy is not None
    assert event_copy.payload == {"email": "john.doe@gmail.com", "password": "*****"}
