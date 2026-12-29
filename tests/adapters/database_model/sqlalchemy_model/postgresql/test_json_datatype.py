from datetime import datetime
from typing import Any

import pytest
from sqlalchemy import types as sa_types

from protean import Aggregate
from protean.fields import field
from protean.utils import _utcnow_func
from protean.utils.globals import current_domain


class Event(Aggregate):
    name: str | None = field(max_length=255, default=None)
    created_at: datetime = field(default_factory=_utcnow_func)
    payload: dict[str, Any] | list[Any] = field(default_factory=dict)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Event)
    test_domain.init(traverse=False)


@pytest.mark.postgresql
def test_json_data_type_association(test_domain):
    database_model_cls = test_domain.repository_for(Event)._database_model
    assert isinstance(
        database_model_cls.payload.property.columns[0].type, sa_types.JSON
    )


@pytest.mark.postgresql
def test_basic_dict_data_type_operations(test_domain):
    database_model_cls = test_domain.repository_for(Event)._database_model

    event = Event(
        name="UserCreated", payload={"email": "john.doe@gmail.com", "password": "*****"}
    )
    event_model_obj = database_model_cls.from_entity(event)

    event_copy = database_model_cls.to_entity(event_model_obj)
    assert event_copy is not None
    assert event_copy.payload == {"email": "john.doe@gmail.com", "password": "*****"}


@pytest.mark.postgresql
def test_json_with_array_data(test_domain):
    database_model_cls = test_domain.repository_for(Event)._database_model

    event = Event(
        name="UserCreated",
        payload=[
            {"email": "john.doe@gmail.com", "password": "*****"},
            {"email": "john.doe1234@gmail.com", "password": "*****"},
        ],
    )
    event_model_obj = database_model_cls.from_entity(event)

    event_copy = database_model_cls.to_entity(event_model_obj)
    assert event_copy is not None
    assert event_copy.payload == [
        {"email": "john.doe@gmail.com", "password": "*****"},
        {"email": "john.doe1234@gmail.com", "password": "*****"},
    ]


@pytest.mark.postgresql
def test_persistence_of_json_with_array_data(test_domain):
    event = Event(
        name="UserCreated",
        payload=[
            {"email": "john.doe@gmail.com", "password": "*****"},
            {"email": "john.doe1234@gmail.com", "password": "*****"},
        ],
    )
    current_domain.repository_for(Event).add(event)

    refreshed_event = current_domain.repository_for(Event).get(event.id)
    assert refreshed_event is not None
    assert refreshed_event.payload == [
        {"email": "john.doe@gmail.com", "password": "*****"},
        {"email": "john.doe1234@gmail.com", "password": "*****"},
    ]
