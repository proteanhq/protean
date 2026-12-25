from datetime import timedelta

import pytest
from pydantic import TypeAdapter

from protean import Aggregate
from protean.fields import field

TD = timedelta(days=-1, seconds=3600, microseconds=7)
POS = timedelta(days=1, seconds=3600)


class Plain(Aggregate):
    v: timedelta | None = None


class Pick(Aggregate):
    v: timedelta | None = field(choices=[TD, POS], default=None)


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(Plain)
    test_domain.register(Pick)
    test_domain.init(traverse=False)


@pytest.mark.parametrize("value", [TD, POS])
def test_probe(value):
    text = str(value)
    ta = TypeAdapter(timedelta)
    for label, fn in [
        ("typeadapter", lambda: ta.validate_python(text)),
        ("plain", lambda: Plain(v=text).v),
        ("choice", lambda: Pick(v=text).v),
        ("choice_iso", lambda: Pick(v=Plain(v=value).to_dict()["v"]).v),
    ]:
        try:
            print(text, label, "->", repr(fn()))
        except Exception as e:
            print(text, label, "-> RAISES", type(e).__name__, str(e)[:120])
