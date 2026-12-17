import pytest

from protean import Entity
from protean.exceptions import ValidationError
from protean.fields import Boolean, Dict, Integer, List
from protean.utils.reflection import fields


class LotteryWithRequiredList(Entity):
    jackpot: Boolean()
    numbers: List(content_type=Integer, required=True)


class LotteryWithRequiredDict(Entity):
    jackpot: Boolean()
    numbers: Dict(required=True)


class LotteryWithDescription(Entity):
    jackpot: Boolean(description="Jackpot won or not")


class Lottery(Entity):
    jackpot: Boolean()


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
