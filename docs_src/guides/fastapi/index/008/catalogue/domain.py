# --8<-- [start:domain]
from protean import Aggregate, Domain
from protean.fields import String

catalogue_domain = Domain(name="Catalogue")


class Product(Aggregate):
    title = String(required=True)


# --8<-- [end:domain]
