from protean.fields import Dict

Any = object()
typing = object()
_protean_any = object()


class Order:
    meta = Dict(required=True)
