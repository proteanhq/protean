# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import String, Text

domain = Domain()


class Book(Aggregate):
    title: String(max_length=255)
    content: Text(required=True)


# --8<-- [end:full]

domain.init()
