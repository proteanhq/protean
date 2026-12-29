from typing import Any

import pytest

from protean import Entity
from protean.exceptions import ValidationError
from protean.fields import field
from protean.utils.reflection import fields


class LotteryWithRequiredList(Entity):
    jackpot: bool | None = None
    numbers: list[int]


class LotteryWithRequiredDict(Entity):
    jackpot: bool | None = None
    numbers: dict[str, Any] | list[Any]


class LotteryWithDescription(Entity):
    jackpot: bool | None = field(description="Jackpot won or not", default=None)


class Lottery(Entity):
    jackpot: bool | None = None


class TestFields:
    def test_lists_can_be_mandatory(self):
        with pytest.raises(ValidationError) as exc:
            LotteryWithRequiredList(jackpot=True)

        assert exc.value.messages == {"numbers": ["is required"]}

    def test_dicts_can_be_mandatory(self):
        with pytest.raises(ValidationError) as exc:
            LotteryWithRequiredDict(jackpot=True)

        assert exc.value.messages == {"numbers": ["is required"]}

    def test_field_description(self):
        assert (
            fields(LotteryWithDescription)["jackpot"].description
            == "Jackpot won or not"
        )

    def test_field_default_description(self):
        assert fields(Lottery)["jackpot"].description is None
