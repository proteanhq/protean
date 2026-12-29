from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


# --8<-- [start:multiple]
from enum import Enum


class PaymentStatus(Enum):
    PENDING = "PENDING"
    PAID = "PAID"
    REFUNDED = "REFUNDED"


class FulfillmentStatus(Enum):
    UNFULFILLED = "UNFULFILLED"
    FULFILLED = "FULFILLED"
    RETURNED = "RETURNED"


class Order(Aggregate):
    payment: PaymentStatus = field(
        transitions={
            PaymentStatus.PENDING: [PaymentStatus.PAID],
            PaymentStatus.PAID: [PaymentStatus.REFUNDED],
        },
        default=PaymentStatus.PENDING,
    )
    fulfillment: FulfillmentStatus = field(
        transitions={
            FulfillmentStatus.UNFULFILLED: [FulfillmentStatus.FULFILLED],
            FulfillmentStatus.FULFILLED: [FulfillmentStatus.RETURNED],
        },
        default=FulfillmentStatus.UNFULFILLED,
    )


# --8<-- [end:multiple]

domain.init()
