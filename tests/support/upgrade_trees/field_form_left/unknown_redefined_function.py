from protean.fields import String


def make_name(): ...


def make_name(): ...  # noqa: F811


class Order:
    value = String(default=make_name)
