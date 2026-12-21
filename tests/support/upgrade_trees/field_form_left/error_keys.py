from protean.fields import String


class Order:
    note = String(
        max_length=5,
        choices=["S", "M"],
        required=True,
        error_messages={
            "invalid": "Bad",
            "invalid_choice": "Pick one",
            "required": "Give one",
        },
    )
