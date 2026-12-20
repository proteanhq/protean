from protean.fields import String


class Order:
    nick = String(max_length=10, error_messages={"required": "Give one"})
