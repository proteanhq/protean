from cached_shop.base import Named


class Titled(Named):
    title: str


Titled(name="a", title="b")
Titled(title="b")  # leaves out name
