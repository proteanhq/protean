from datetime import timedelta

import pytest

from protean import Aggregate
from protean.fields import field

LATE = timedelta(days=-1, hours=1)


class Plain(Aggregate):
    v: timedelta | None = None


class Pick(Aggregate):
    v: timedelta | None = field(choices=[LATE], default=None)


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(Plain)
    test_domain.register(Pick)
    test_domain.init(traverse=False)


@pytest.mark.parametrize(
    "text,expected",
    [
        ("-1 day", timedelta(days=-1)),
        ("-1 day, 0:00:00", timedelta(days=-1)),
        ("-1:00:00", timedelta(hours=-1)),
        ("1 day, 1:00:00", timedelta(days=1, hours=1)),
        ("-PT23H", timedelta(days=-1, hours=1)),
    ],
)
def test_keeps(text, expected):
    assert Plain(v=text).v == expected


def test_choice_iso():
    assert Pick(v="-PT23H").v == LATE
