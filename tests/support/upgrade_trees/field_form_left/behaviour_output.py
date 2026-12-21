from protean.fields import String

Email = String(max_length=254)


class Order:
    title = String(required=True)
    nickname = String(max_length=20, default="anon")
