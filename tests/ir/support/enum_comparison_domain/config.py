"""A module-level object that is no Enum, for a ``.value`` operand that names no member."""


class _Setting:
    value = "shipped"


class Defaults:
    DEFAULT = _Setting()
