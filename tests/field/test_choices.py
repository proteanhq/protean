from enum import Enum

import pytest

from protean import ValueObject
from protean.exceptions import ValidationError
from protean.fields import String


class StatusChoices(Enum):
    PENDING = "Pending"
    SUCCESS = "Success"
    ERROR = "Error"


class StatusVO(ValueObject):
    status: String(max_length=10, choices=StatusChoices)


class StatusVOWithListChoices(ValueObject):
    status: String(max_length=10, choices=["Pending", "Success", "Error"])


def test_choices_as_enum():
    vo = StatusVO(status="Pending")
    assert vo.status == "Pending"

    with pytest.raises(ValidationError):
        StatusVO(status="Failure")


def test_choices_as_list():
    vo = StatusVOWithListChoices(status="Pending")
    assert vo.status == "Pending"

    with pytest.raises(ValidationError):
        StatusVOWithListChoices(status="Failure")
