"""Handlers whose conversion the rule ties to ``OrderItemPayload``."""

from protean import CommandHandler, EventHandler, handle
from tests.ir.support.value_object_entity_mismatch_domain import elements
from tests.ir.support.value_object_entity_mismatch_domain.elements import (
    Order,
    OrderItem,
    OrderItemPayload,
    OrderPlaced,
    PlaceOrder,
)
from tests.ir.support.value_object_entity_mismatch_domain.elements import (
    OrderItem as RenamedItem,
)


class ListComprehension(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return [OrderItem.from_value_object(item) for item in command.items]


class SetField(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return [OrderItem.from_value_object(item) for item in command.unique_items]


class ForLoop(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        placed = []
        for item in command.items:
            placed.append(OrderItem.from_value_object(item))  # noqa: PERF401 - the form under test
        return placed


class SingleField(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return OrderItem.from_value_object(command.item)


class InlineConstruction(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return OrderItem.from_value_object(OrderItemPayload(sku="A-1"))


class LocalName(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        payload = OrderItemPayload(sku="A-1")
        return OrderItem.from_value_object(payload)


class AnnotatedLocalName(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        payload: OrderItemPayload = OrderItemPayload(sku="A-1")
        return OrderItem.from_value_object(payload)


class SameClassOnTwoBranches(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        if command.note:
            payload = OrderItemPayload(sku="A-1")
        else:
            payload = OrderItemPayload(sku="A-2")
        return OrderItem.from_value_object(payload)


class PositionalOnlyParameter(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder, /):
        return OrderItem.from_value_object(command.item)


class KeywordOnlyParameter(CommandHandler, part_of=Order):
    def place(self, *, command: PlaceOrder):
        return OrderItem.from_value_object(command.item)


class DottedAnnotation(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: elements.PlaceOrder):
        return elements.OrderItem.from_value_object(command.item)


class MethodLocalImport(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        from tests.ir.support.value_object_entity_mismatch_domain.elements import (
            OrderItem as Line,
        )

        return Line.from_value_object(command.item)


class ModuleImportUnderAnotherName(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return RenamedItem.from_value_object(command.item)


class ConstructionInAnAsyncLoop(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    async def place(self, command: PlaceOrder):
        async for _ in command.notes:
            return OrderItem.from_value_object(OrderItemPayload(sku="A-1"))


class ConditionOfAComprehension(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return [
            note
            for item in command.items
            for note in command.notes
            if OrderItem.from_value_object(item)
        ]


class NestedComprehension(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return [
            [OrderItem.from_value_object(item) for note in command.notes]
            for item in command.items
        ]


class CallInTheOutermostIterable(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        item = OrderItemPayload(sku="A-1")
        return [str(item) for item in [OrderItem.from_value_object(item)]]


class FromAnEvent(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def place(self, event: OrderPlaced):
        return [OrderItem.from_value_object(item) for item in event.items]
