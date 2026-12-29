from protean import Aggregate

built = [
    type(
        "Customer",
        (Aggregate,),
        {"__module__": __name__, "__annotations__": {"name": str}},
    )
]
