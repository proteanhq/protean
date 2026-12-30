from pydantic import field_validator

from protean import Aggregate


class Account(Aggregate):
    name: str | None = None

    @field_validator("name", mode="before")
    @classmethod
    def lower_name(cls, value):
        return value.lower()
