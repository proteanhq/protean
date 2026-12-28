from protean import Aggregate, Command, Entity, Projection, ValueObject, handle


class Order(Aggregate):
    def defaults(self):  # DEFAULTS_HOOK_REMOVED
        self.default = 1

    def default(self):
        return None


class Line(Entity, part_of=Order):
    @handle
    def defaults(self):  # DEFAULTS_HOOK_REMOVED
        return None


class Money(ValueObject):
    async def defaults(self):  # DEFAULTS_HOOK_REMOVED
        def defaults():
            return None


class OrderList(Projection):
    def defaults(self):  # DEFAULTS_HOOK_REMOVED
        return None


class PlaceOrder(Command, part_of=Order):
    def defaults(self):
        return None


class Settings:
    def defaults(self):
        return None


def defaults():
    return None
