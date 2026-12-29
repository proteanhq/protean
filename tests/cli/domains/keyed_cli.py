from protean import Aggregate, Domain, Index
from protean.fields import field

domain = Domain(name="KeyedCLI")
domain.config["databases"]["default"] = {
    "provider": "sqlite",
    "database_uri": "sqlite:///:memory:",
}


# The only index covers the identity. Rendering it for MySQL reads
# ``identity_type`` off ``current_domain``, which needs a pushed context.
class Article(Aggregate, indexes=[Index("id", "slug", name="ix_keyed")]):
    slug: str | None = field(max_length=64, default=None)
