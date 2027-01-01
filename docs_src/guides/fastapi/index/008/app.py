import importlib.util
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

from protean.domain.context import has_domain_context
from protean.integrations.fastapi import DomainContextMiddleware
from protean.utils.globals import current_domain


def _load_domain(folder: str):
    """Run ``<folder>/domain.py`` beside this file, entered in ``sys.modules`` first."""
    name = f"fastapi_index_008_{folder}"
    path = Path(__file__).parent / folder / "domain.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


identity = _load_domain("identity")
catalogue = _load_domain("catalogue")
identity_domain = identity.identity_domain
catalogue_domain = catalogue.catalogue_domain


# --8<-- [start:multi-domain]
@asynccontextmanager
async def lifespan(app: FastAPI):
    initialized = []
    try:
        # Initialize all domains
        for d in [identity_domain, catalogue_domain]:
            d.init()
            initialized.append(d)
            with d.domain_context():
                d.setup_database()
        yield
    finally:
        # Shutdown: close only the domains whose init() finished, in reverse order
        for d in reversed(initialized):
            d.close()


app = FastAPI(lifespan=lifespan)

app.add_middleware(
    DomainContextMiddleware,
    route_domain_map={
        "/customers": identity_domain,
        "/products": catalogue_domain,
    },
)
# --8<-- [end:multi-domain]


@app.get("/{path:path}")
def active_domain(path: str) -> dict:
    return {"domain": current_domain.name if has_domain_context() else None}
