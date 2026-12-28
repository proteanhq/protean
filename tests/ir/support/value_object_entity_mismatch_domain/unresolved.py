"""Handlers that give no ``VALUE_OBJECT_ENTITY_MISMATCH`` finding.

The bodies are read as source and never run.
"""

import contextlib

from protean import CommandHandler, handle
from tests.ir.support.value_object_entity_mismatch_domain.elements import (
    Order,
    OrderItem,
    OrderItemPayload,
    PlaceOrder,
    RefundPayload,
    Unregistered,
)


def build() -> OrderItemPayload:
    return OrderItemPayload(sku="A-1")


class NoAnnotation(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command):
        return OrderItem.from_value_object(command.item)


class UnionAnnotation(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder | None):
        return OrderItem.from_value_object(command.item)


class VariadicParameter(CommandHandler, part_of=Order):
    def place(self, *commands: PlaceOrder):
        return OrderItem.from_value_object(commands.item)


class KeywordParameters(CommandHandler, part_of=Order):
    def place(self, **commands: PlaceOrder):
        return OrderItem.from_value_object(commands.item)


class AnnotationBoundInTheClass(CommandHandler, part_of=Order):
    PlaceOrder = RefundPayload

    def place(self, command: PlaceOrder):
        return OrderItem.from_value_object(command.item)


class AnnotationIsNoMessage(CommandHandler, part_of=Order):
    def place(self, item: OrderItemPayload):
        return OrderItem.from_value_object(item.sku)


class TwoClassesOnTwoBranches(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        if command.note:
            payload = OrderItemPayload(sku="A-1")
        else:
            payload = RefundPayload(sku="A-1")
        return OrderItem.from_value_object(payload)


class ImportOnOneBranch(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        payload = OrderItemPayload(sku="A-1")
        if command.note:
            from os import path as payload
        return OrderItem.from_value_object(payload)


class CaptureOnOneBranch(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        payload = OrderItemPayload(sku="A-1")
        match command.notes:
            case [payload]:
                pass
        return OrderItem.from_value_object(payload)


class WalrusInAComprehension(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        payload = OrderItemPayload(sku="A-1")
        notes = [payload := note for note in command.notes]
        return notes, OrderItem.from_value_object(payload)


class WalrusInTheSameExpression(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        payload = OrderItemPayload(sku="A-1")
        return (payload := build()) and OrderItem.from_value_object(payload)


class NonlocalInANestedFunction(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        payload = OrderItemPayload(sku="A-1")

        def swap():
            nonlocal payload
            payload = RefundPayload(sku="A-1")

        swap()
        return OrderItem.from_value_object(payload)


class WithTarget(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        with contextlib.nullcontext(build()) as payload:
            return OrderItem.from_value_object(payload)


class WithTargetOfAConstruction(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        with OrderItemPayload(sku="A-1") as payload:
            return OrderItem.from_value_object(payload)


class AugmentedAssignment(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        payload = build()
        payload += OrderItemPayload(sku="A-1")
        return OrderItem.from_value_object(payload)


class FunctionResult(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return OrderItem.from_value_object(build())


class NameHoldsAFunctionResult(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        payload = build()
        return OrderItem.from_value_object(payload)


class NestedFunction(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        def convert():
            return OrderItem.from_value_object(command.item)

        return convert()


class LaterGenerator(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return [
            OrderItem.from_value_object(item)
            for note in command.notes
            for item in command.items
        ]


class InnerComprehension(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return [
            [OrderItem.from_value_object(item) for item in command.items]
            for note in command.notes
        ]


class FieldReadInAComprehension(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return [OrderItem.from_value_object(command.item) for note in command.notes]


class LocalNameReadInAComprehension(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        payload = OrderItemPayload(sku="A-1")
        return [OrderItem.from_value_object(payload) for note in command.notes]


class LaterGeneratorRebinds(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return [
            OrderItem.from_value_object(item)
            for item in command.items
            for item in command.notes
        ]


class NestedComprehensionRebinds(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return [
            [OrderItem.from_value_object(item) for item in command.notes]
            for item in command.items
        ]


class TupleTargetInAComprehension(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return [OrderItem.from_value_object(item) for item, _ in command.items]


class TupleTargetInALoop(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        for item, _ in command.items:
            OrderItem.from_value_object(item)


class LoopItemReassigned(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        for item in command.items:
            item = build()
            OrderItem.from_value_object(item)


class LoopOverAFunctionResult(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        for item in sorted(command.items):
            OrderItem.from_value_object(item)


class CommandRebound(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        command = build()
        return OrderItem.from_value_object(command.item)


class CommandReboundByAnImport(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        if self:
            import os as command
        return OrderItem.from_value_object(command.item)


class KeywordArgument(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return OrderItem.from_value_object(vo=command.item)


class StarredArgument(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return OrderItem.from_value_object(*command.items)


class TextField(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return OrderItem.from_value_object(command.note)


class ListField(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return OrderItem.from_value_object(command.items)


class IteratedDictField(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return [OrderItem.from_value_object(item) for item in command.items_by_sku]


class IteratedSingleField(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return [OrderItem.from_value_object(item) for item in command.item]


class UndeclaredField(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return OrderItem.from_value_object(command.missing)


class NestedAttribute(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return OrderItem.from_value_object(command.item.item)


class ReceiverRebound(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder, OrderItem=None):
        return OrderItem.from_value_object(command.item)


class ConstructorRebound(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder, OrderItemPayload=None):
        return OrderItem.from_value_object(OrderItemPayload(sku="A-1"))


class OtherReceiver(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return RefundPayload.from_value_object(command.item)


class UnregisteredValueObject(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return OrderItem.from_value_object(Unregistered(sku="A-1"))
