import logging

from protean import Aggregate, Command, CommandHandler
from protean.fields import auto
from protean.utils.mixins import handle


class Order(Aggregate):
    order_id: str = auto(identifier=True)
    customer: str | None = None


class PlaceOrder(Command, part_of=Order):
    order_id: str | None = None
    customer: str | None = None


class CancelOrder(Command, part_of=Order):
    order_id: str | None = None
    reason: str | None = None


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def handle_place_order(self, command: PlaceOrder) -> None:
        pass


class FullOrderHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder) -> None:
        pass

    @handle(CancelOrder)
    def cancel(self, command: CancelOrder) -> None:
        pass


class TestCommandWithoutHandlerWarning:
    def test_command_without_handler_logs_warning(self, test_domain, caplog):
        test_domain.register(Order)
        test_domain.register(CancelOrder)

        with caplog.at_level(logging.WARNING, logger="protean.domain"):
            test_domain.init(traverse=False)

        assert any(
            "CancelOrder" in record.message and "handler" in record.message
            for record in caplog.records
        )

    def test_command_with_handler_no_warning(self, test_domain, caplog):
        test_domain.register(Order)
        test_domain.register(PlaceOrder)
        test_domain.register(OrderCommandHandler)

        caplog.clear()
        with caplog.at_level(logging.WARNING, logger="protean.domain"):
            test_domain.init(traverse=False)

        # The caplog.clear() above leaves only the records of this test's init().
        assert not any(
            "PlaceOrder" in record.message and "handler" in record.message
            for record in caplog.records
        )

    def test_mixed_handled_and_unhandled_commands(self, test_domain, caplog):
        test_domain.register(Order)
        test_domain.register(PlaceOrder)
        test_domain.register(CancelOrder)
        test_domain.register(OrderCommandHandler)

        with caplog.at_level(logging.WARNING, logger="protean.domain"):
            test_domain.init(traverse=False)

        warning_messages = [
            r.message for r in caplog.records if r.levelno >= logging.WARNING
        ]
        assert any("CancelOrder" in msg for msg in warning_messages)
        assert not any("PlaceOrder" in msg for msg in warning_messages)

    def test_all_commands_handled_no_warnings(self, test_domain, caplog):
        test_domain.register(Order)
        test_domain.register(PlaceOrder)
        test_domain.register(CancelOrder)
        test_domain.register(FullOrderHandler)

        caplog.clear()
        with caplog.at_level(logging.WARNING, logger="protean.domain"):
            test_domain.init(traverse=False)

        assert not any(
            "does not have a registered handler" in record.message
            for record in caplog.records
        )
