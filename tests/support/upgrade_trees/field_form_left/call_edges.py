import protean.fields as pf
from protean.fields import Identifier, List, String


class Order:
    repeated = String(50, max_length=50)
    unknown = String(max_length=5, colour=1)
    crowded = String(50, 1, True, 4)
    first = second = String(max_length=5, required=True)
    wrapped = (String(max_length=5),)
    code = pf.String(max_length=5, required=True)
    keys = List(content_type=Identifier)
