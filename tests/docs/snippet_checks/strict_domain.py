# A domain that fails the page as soon as the runner calls its init().
from protean import Domain


class Strict(Domain):
    def init(self, traverse=True):
        raise RuntimeError("init ran")


strict = Strict(name="Strict")
