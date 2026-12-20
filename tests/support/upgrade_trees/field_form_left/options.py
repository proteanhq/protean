from protean.fields import String


class Order:
    size = String(
        max_length=2,
        unique=True,
        choices=("S", "M"),
        description="Size",
        sanitize=True,
        required=True,
    )
