import typing

from protean.fields import Dict, List

JSONValue = typing.Any


class Order:
    items = List()
    metadata = Dict()
