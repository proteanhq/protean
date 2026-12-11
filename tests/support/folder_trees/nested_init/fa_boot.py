from pathlib import Path

from protean.domain import Domain
from tests.support.folder_trees.links import domains

inner = Domain(name="Inner", root_path=str(Path(__file__).parent / "fa_inner"))
domains["inner"] = inner
inner.init()
