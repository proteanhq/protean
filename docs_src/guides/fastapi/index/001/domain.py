from protean.domain.context import has_domain_context
from protean.utils.globals import current_domain

# isort: split

# --8<-- [start:basic]
from fastapi import FastAPI

from protean import Domain
from protean.integrations.fastapi import DomainContextMiddleware

identity_domain = Domain(name="Identity")
# --8<-- [end:basic]

# --8<-- [start:basic-catalogue]
catalogue_domain = Domain(name="Catalogue")
# --8<-- [end:basic-catalogue]

# --8<-- [start:basic-app]
app = FastAPI()

app.add_middleware(
    DomainContextMiddleware,
    route_domain_map={
        "/customers": identity_domain,
        "/products": catalogue_domain,
    },
)
# --8<-- [end:basic-app]


@app.get("/{path:path}")
def active_domain(path: str) -> dict:
    return {"domain": current_domain.name if has_domain_context() else None}
