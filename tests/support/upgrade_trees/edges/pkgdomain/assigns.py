from pkgdomain import domain


class P:
    pass


class Q:
    pass


class R:
    pass


P2: type = domain.aggregate(P)
S = T = domain.aggregate(Q)
R = domain.aggregate(R)
