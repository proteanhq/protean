from protean import Domain

domain = Domain()


class Order:
    named = True

    @classmethod
    def build(cls):
        domain.aggregate(Order)
