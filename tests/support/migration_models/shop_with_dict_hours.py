from protean import Domain

domain = Domain(name="Shop")


@domain.aggregate
class Shop:
    opens: dict[str, int] | None = None
