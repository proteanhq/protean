from protean import Aggregate
from protean.fields import String

built = [type("Customer", (Aggregate,), {"__module__": __name__, "name": String()})]
