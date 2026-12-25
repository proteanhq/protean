from datetime import timedelta

import pytest

from protean import Aggregate
from protean.fields import field

TD = timedelta(days=-1, seconds=3600, microseconds=7)


class Plain(Aggregate):
    v: timedelta | None = None


class Pick(Aggregate):
    v: timedelta | None = field(choices=[TD, timedelta(hours=2)], default=None)


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(Plain)
    test_domain.register(Pick)
    test_domain.init(traverse=False)


@pytest.mark.parametrize("text_of", ["to_dict", "str"])
def test_plain_and_choice_agree(text_of):
    text = Plain(v=TD).to_dict()["v"] if text_of == "to_dict" else str(TD)
    print(repr(text))
    plain_ok = pick_ok = True
    try:
        Plain(v=text)
    except Exception:
        plain_ok = False
    try:
        Pick(v=text)
    except Exception:
        pick_ok = False
    assert plain_ok == pick_ok, f"{text!r}: plain={plain_ok} choice={pick_ok}"
