from datetime import timedelta

import pytest

from protean import Aggregate, ValueObject
from protean.fields import ValueObject as ValueObjectField
from protean.fields import field

LATE = timedelta(days=-1, hours=1)
WRONG = timedelta(days=-2, hours=23)


class Box(ValueObject):
    v: timedelta | None = None


class Holder(Aggregate):
    many: list[timedelta] = field(default_factory=list)
    uniq: set[timedelta] = field(default_factory=set)
    by_key: dict[str, timedelta] | None = None
    box = ValueObjectField(Box)


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(Box)
    test_domain.register(Holder)
    test_domain.init(traverse=False)


def test_positions():
    t = str(LATE)
    h = Holder(many=[t], uniq={t}, by_key={"a": t}, box=Box(v=t))
    assert h.many == [WRONG]
    assert h.uniq == {WRONG}
    assert h.by_key == {"a": WRONG}
    assert h.box.v == WRONG
