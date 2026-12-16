from protean import Domain


class ShopDomain(Domain):
    pass


domain = ShopDomain(name="Shop")
domain.config["command_processing"] = "sync"
