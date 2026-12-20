from protean.fields import String


class Order:
    title = String(required=True)
    nickname = String(max_length=20, default="anon")
