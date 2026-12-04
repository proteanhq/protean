"""The JSON serializer behind the SQLAlchemy adapter's JSON columns."""

import json
from datetime import datetime

import pytest

from protean.adapters.database.sqlalchemy import _custom_json_dumps
from protean.core.value_object import BaseValueObject
from protean.fields import String


class Dimension(BaseValueObject):
    unit = String()


def test_a_value_object_serializes_as_its_dict(test_domain):
    test_domain.register(Dimension)
    test_domain.init(traverse=False)

    serialized = _custom_json_dumps({"width": Dimension(unit="cm")})

    assert json.loads(serialized) == {"width": {"unit": "cm"}}


def test_a_value_json_cannot_store_raises_type_error_naming_its_type():
    with pytest.raises(TypeError) as exc_info:
        _custom_json_dumps({"listed_at": datetime(2026, 1, 1)})

    assert str(exc_info.value) == "Object of type datetime is not JSON serializable"
