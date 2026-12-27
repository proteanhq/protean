from pydantic import field_validator

from protean import Aggregate
from protean.fields import String


class Account(Aggregate):
    name: String()

    @field_validator("name", mode="before")
    @classmethod
    def lower_name(cls, value):
        return value.lower()
