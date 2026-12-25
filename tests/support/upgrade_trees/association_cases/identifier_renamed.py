from protean import Domain
from protean.fields import HasMany, Reference, String

d = Domain()


@d.aggregate
class HTTPRoute:
    key = String(identifier=True, max_length=5, referenced_as="code")
    hops = HasMany("Hop")


@d.entity(part_of=HTTPRoute)
class Hop:
    http_route = Reference(HTTPRoute)
