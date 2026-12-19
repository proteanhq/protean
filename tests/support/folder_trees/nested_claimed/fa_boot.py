from pathlib import Path

from protean.domain import Domain
from tests.support.folder_trees.links import domains

billing = Domain(name="Billing", root_path=str(Path(__file__).parent / "fa_billing"))
domains["billing"] = billing
billing.init()
