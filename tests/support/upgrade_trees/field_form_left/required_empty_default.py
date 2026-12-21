from protean.fields import String, Text


class Order:
    note = String(max_length=20, required=True, default="")
    body = Text(required=True, default="")
    nickname = String(max_length=20, required=True, default=None)
    label = String(max_length=20, required=True, default="anon")
