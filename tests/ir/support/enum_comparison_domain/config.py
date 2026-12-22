"""Module-level objects for ``.value`` operands that name no Enum member."""


class _Setting:
    value = "shipped"


class Defaults:
    DEFAULT = _Setting()


class _RaisingMeta(type):
    def __getattr__(cls, name: str):
        if name == "BROKEN":
            raise RuntimeError(name)
        raise AttributeError(name)


class Lazy(metaclass=_RaisingMeta):
    """A class whose metaclass raises an error other than ``AttributeError``."""


def __getattr__(name: str):
    # A lazy loader (PEP 562) that raises an error other than ``AttributeError``.
    if name == "LAZY":
        raise KeyError(name)
    raise AttributeError(name)
