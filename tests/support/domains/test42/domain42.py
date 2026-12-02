"""Test domain module that raises an exception whose ``__str__`` raises.

The CLI loaders format the exception into their error message, so this module
checks that a message that cannot be rendered still gives a load error.
"""


class UnprintableError(Exception):
    def __str__(self) -> str:
        raise ValueError("__str__ fails")


raise UnprintableError()
