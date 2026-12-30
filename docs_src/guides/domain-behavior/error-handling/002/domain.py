from protean import Aggregate, Domain

domain = Domain()


# --8<-- [start:cancel]
from protean.exceptions import InvalidStateError


class Order(Aggregate):
    status: str = "draft"

    def cancel(self):
        if self.status == "shipped":
            raise InvalidStateError("Cannot cancel a shipped order")
        self.status = "cancelled"


# --8<-- [end:cancel]

domain.init()
