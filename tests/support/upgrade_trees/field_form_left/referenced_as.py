from protean.fields import String


class Order:
    name = String(max_length=10, referenced_as="nm")
