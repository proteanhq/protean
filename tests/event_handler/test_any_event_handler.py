import pytest

from protean import Event, EventHandler
from protean.exceptions import IncorrectUsageError
from protean.utils.mixins import handle


class AllEventHandler(EventHandler, stream_category="$all"):
    @handle("$any")
    def universal_handler(self, event: EventHandler) -> None:
        pass


class MultipleAnyEventHandler(EventHandler, stream_category="$all"):
    @handle("$any")
    def handler1(self, event: Event) -> None:
        pass

    @handle("$any")
    def handler2(self, event: Event) -> None:
        pass


def test_any_handler(test_domain):
    test_domain.register(AllEventHandler)
    test_domain.init(traverse=False)

    assert set(AllEventHandler._handlers) == {"$any"}
    assert AllEventHandler._handlers["$any"] == {AllEventHandler.universal_handler}


def test_that_a_second_any_handler_method_raises_error(test_domain):
    test_domain.register(MultipleAnyEventHandler)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    assert "`MultipleAnyEventHandler`" in str(exc.value)
    assert "`handler1` and `handler2`" in str(exc.value)
