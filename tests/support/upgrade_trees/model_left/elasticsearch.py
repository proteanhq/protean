from protean import Domain
from protean.fields import String

d = Domain()


@d.aggregate
class Reserved:
    source = String(referenced_as="_source")
    version = String(referenced_as="entity_version")
    allowed = String(referenced_as="_version_label")
