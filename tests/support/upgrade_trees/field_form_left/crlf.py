from protean.fields import String


class Order:
    # Before.
    name = String(max_length=50, required=True)  # After.
    # End.
