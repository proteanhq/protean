from protean import Domain, Index
from protean.fields import String

domain = Domain(name="KeyedCLI")
domain.config["databases"]["default"] = {
    "provider": "sqlite",
    "database_uri": "sqlite:///:memory:",
}


# The only index covers the identity. Rendering it for MySQL reads
# ``identity_type`` off ``current_domain``, which needs a pushed context.
@domain.aggregate(indexes=[Index("id", "slug", name="ix_keyed")])
class Article:
    slug: String(max_length=64)
