import os

from protean import Domain

shop = Domain(root_path=os.environ.get("SHOP_ROOT"), name="Shop")
