from protean import Aggregate, Domain

domain = Domain(name="Catalogue")


# --8<-- [start:aggregates]
class Product(Aggregate, limit=500): ...


class AuditLog(Aggregate, limit=None): ...


# --8<-- [end:aggregates]

domain.init()
