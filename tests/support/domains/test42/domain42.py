"""A domain module that raises an exception whose ``__str__`` raises.

The CLI loaders put the exception into their error message. Tests load it and
expect a load error even though the message cannot render.
"""


class UnprintableError(Exception):
    def __str__(self) -> str:
        raise ValueError("__str__ fails")


raise UnprintableError()
