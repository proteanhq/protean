from protean.fields import String, String as S  # noqa: I001

Email = S(max_length=254)


class Order:
    name = String(max_length=5, required=True)
