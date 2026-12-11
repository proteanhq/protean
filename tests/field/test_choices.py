from enum import Enum

import pytest

from protean.core.value_object import BaseValueObject
from protean.exceptions import ValidationError
from protean.fields import String


def test_choices_as_enum():
    class StatusChoices(Enum):
        PENDING = "Pending"
        SUCCESS = "Success"
        ERROR = "Error"

    class StatusVO(BaseValueObject):
        status: String(max_length=10, choices=StatusChoices)

    vo = StatusVO(status="Pending")
    assert vo.status == "Pending"

    with pytest.raises(ValidationError):
        StatusVO(status="Failure")


def test_choices_as_list():
    class StatusVO(BaseValueObject):
        status: String(max_length=10, choices=["Pending", "Success", "Error"])

    vo = StatusVO(status="Pending")
    assert vo.status == "Pending"

    with pytest.raises(ValidationError):
        StatusVO(status="Failure")
