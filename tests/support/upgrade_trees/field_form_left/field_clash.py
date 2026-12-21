from dataclasses import field

from protean.fields import Boolean, String


class Order:
    metadata = field()
    name = String(max_length=5, required=True)
    active = Boolean(required=True)
