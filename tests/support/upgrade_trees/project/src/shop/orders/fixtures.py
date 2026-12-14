from tests.support import make_domain

test_domain = make_domain()


@test_domain.aggregate
class Sample:
    pass
