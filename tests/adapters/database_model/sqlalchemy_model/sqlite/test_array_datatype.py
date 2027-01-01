from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import types as sa_types

from protean import Aggregate
from protean.exceptions import ValidationError
from protean.fields import FieldSpec, field


class ArrayUser(Aggregate):
    email: str = field(max_length=255, unique=True)
    # Takes a datetime item, which a ``list[Any]`` annotation refuses.
    roles = FieldSpec(list[Any], default=list)


class IntegerArrayUser(Aggregate):
    email: str = field(max_length=255, unique=True)
    roles: list[int] = field(default_factory=list)


@pytest.mark.sqlite
def test_array_data_type_association(test_domain):
    test_domain.register(ArrayUser)

    database_model_cls = test_domain.repository_for(ArrayUser)._database_model
    assert isinstance(database_model_cls.roles.property.columns[0].type, sa_types.JSON)


@pytest.mark.sqlite
def test_basic_array_data_type_operations(test_domain):
    test_domain.register(ArrayUser)

    database_model_cls = test_domain.repository_for(ArrayUser)._database_model

    user = ArrayUser(email="john.doe@gmail.com", roles=["ADMIN", "USER"])
    user_model_obj = database_model_cls.from_entity(user)

    user_copy = database_model_cls.to_entity(user_model_obj)
    assert user_copy is not None
    assert user_copy.roles == ["ADMIN", "USER"]


@pytest.mark.sqlite
def test_array_content_type_validation(test_domain):
    test_domain.register(ArrayUser)
    test_domain.register(IntegerArrayUser)

    for kwargs in [
        {"email": "john.doe@gmail.com", "roles": [1, 2]},
        {"email": "john.doe@gmail.com", "roles": ["1", 2]},
        {"email": "john.doe@gmail.com", "roles": [1.0, 2.0]},
        {"email": "john.doe@gmail.com", "roles": [datetime.now(UTC)]},
    ]:
        try:
            ArrayUser(**kwargs)
        except ValidationError:
            pytest.fail("Failed to convert integers into strings in List field type")

    database_model_cls = test_domain.repository_for(IntegerArrayUser)._database_model
    user = IntegerArrayUser(email="john.doe@gmail.com", roles=[1, 2])
    user_model_obj = database_model_cls.from_entity(user)

    user_copy = database_model_cls.to_entity(user_model_obj)
    assert user_copy is not None
    assert user_copy.roles == [1, 2]

    for kwargs in [
        {"email": "john.doe@gmail.com", "roles": ["ADMIN", "USER"]},
        {"email": "john.doe@gmail.com", "roles": [datetime.now(UTC)]},
    ]:
        with pytest.raises(ValidationError) as exception:
            IntegerArrayUser(**kwargs)
        assert "roles" in exception.value.messages
