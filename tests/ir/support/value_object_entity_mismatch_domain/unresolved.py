"""Handlers that give no ``VALUE_OBJECT_ENTITY_MISMATCH`` finding.

The bodies are read as source and never run.
"""

import contextlib

from protean import CommandHandler, handle
from tests.ir.support.value_object_entity_mismatch_domain.elements import (
    Order,
    OrderItem,
    OrderItemPayload,
    Parcel,
    PlaceOrder,
    RefundPayload,
    Unregistered,
)

Line = OrderItem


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
    def place(self, parcel: Parcel):
        return OrderItem.from_value_object(parcel.item)


class ParameterIsTheValueObject(CommandHandler, part_of=Order):
    def place(self, item: OrderItemPayload):
        return OrderItem.from_value_object(item)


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


class FunctionResultOnOneBranch(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        if command.note:
            payload = OrderItemPayload(sku="A-1")
        else:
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


class LoopItemReassignedOnOneBranch(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        for item in command.items:
            if command.note:
                item = build()
            OrderItem.from_value_object(item)


class AsyncLoop(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    async def place(self, command: PlaceOrder):
        async for item in command.items:
            OrderItem.from_value_object(item)


class AsyncComprehension(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    async def place(self, command: PlaceOrder):
        return [OrderItem.from_value_object(item) async for item in command.items]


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


class CommandReboundOnOneBranch(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        if command.note:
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
        return OrderItem.from_value_object(*command.item)


class TextField(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return OrderItem.from_value_object(command.note)


class ListField(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return OrderItem.from_value_object(command.items)


class SetField(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return OrderItem.from_value_object(command.unique_items)


class DictField(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return OrderItem.from_value_object(command.items_by_sku)


class GeneratedField(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return OrderItem.from_value_object(command.generated)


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


class OtherClassMethod(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return OrderItem.label(command.item)


class AliasedReceiver(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return Line.from_value_object(command.item)


class MethodPassedToMap(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return list(map(OrderItem.from_value_object, command.items))


class TypeStatementRebinds(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        payload = OrderItemPayload(sku="A-1")
        type payload = int  # noqa: PYI042 - rebinds the name under test
        return OrderItem.from_value_object(payload)


class ReceiverIsATypeParameter(CommandHandler, part_of=Order):
    def place[OrderItem](self, command: PlaceOrder):
        return OrderItem.from_value_object(command.item)


class ConstructorIsATypeParameter(CommandHandler, part_of=Order):
    def place[OrderItemPayload](self, command: PlaceOrder):
        return OrderItem.from_value_object(OrderItemPayload(sku="A-1"))


class AnnotationIsATypeParameter(CommandHandler, part_of=Order):
    def place[PlaceOrder](self, command: PlaceOrder):
        return OrderItem.from_value_object(command.item)


class MethodDefinedTwice(CommandHandler, part_of=Order):
    def place(self, command: PlaceOrder):
        return OrderItem.from_value_object(command.item)

    def place(self, command: PlaceOrder):  # noqa: F811 - the form under test
        return command.note
