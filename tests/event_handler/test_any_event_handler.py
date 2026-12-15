import pytest

from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.exceptions import IncorrectUsageError
from protean.utils.mixins import handle


class AllEventHandler(BaseEventHandler):
    @handle("$any")
    def universal_handler(self, event: BaseEventHandler) -> None:
        pass


class MultipleAnyEventHandler(BaseEventHandler):
    @handle("$any")
    def handler1(self, event: BaseEvent) -> None:
        pass

    @handle("$any")
    def handler2(self, event: BaseEvent) -> None:
        pass


def test_any_handler(test_domain):
    test_domain.register(AllEventHandler, stream_category="$all")
    test_domain.init(traverse=False)

    assert set(AllEventHandler._handlers) == {"$any"}
    assert AllEventHandler._handlers["$any"] == {AllEventHandler.universal_handler}


def test_that_a_second_any_handler_method_raises_error(test_domain):
    test_domain.register(MultipleAnyEventHandler, stream_category="$all")

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    assert "`MultipleAnyEventHandler`" in str(exc.value)
    assert "`handler1` and `handler2`" in str(exc.value)
