# --8<-- [start:domain]
from protean import Aggregate, Domain

catalogue_domain = Domain(name="Catalogue")


class Product(Aggregate):
    title: str


# --8<-- [end:domain]
