from protean import Aggregate
from protean.fields import Custom


def test_tone():
    from enum import Enum as Base

    class Tone(Base):
        WARM = "warm"

    class Song(Aggregate):
        x = Custom(Tone)

    assert Song


def test_plain():
    from enum import Enum as Base

    Base = object  # noqa: F811

    class Plain(Base):
        WARM = "warm"

    class Song(Aggregate):
        y = Custom(Plain)

    assert Song
