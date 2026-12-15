from protean import EventHandler


class AuditHandler(EventHandler, part_of="Order"):
    pass
