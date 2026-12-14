from pkgdomain import domain


class A:
    pass


class B:
    pass


class C:
    pass


if domain:
    domain.register(A)
x = 1; domain.register(B)  # fmt: skip
domain.register(C)  # registers C
