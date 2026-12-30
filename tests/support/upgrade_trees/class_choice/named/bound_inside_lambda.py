from protean import Domain

domain = Domain()


class Order:
    named = True


class Other:
    pass


def helper(found=lambda: (Order := Other)):  # noqa: F841
    return found


domain.aggregate(Order)
