from protean import Aggregate, Domain, Index, Q

domain = Domain(name="ShopCLI")
domain.config["databases"]["default"] = {
    "provider": "sqlite",
    "database_uri": "sqlite:///:memory:",
}


class Product(
    Aggregate,
    indexes=[
        Index(
            "status",
            "priority",
            desc=("priority",),
            where=Q(status__in=["active"]),
            name="ix_prod_active",
        ),
        Index("sku", unique=True),
    ],
):
    status: str
    priority: int = 0
    sku: str
