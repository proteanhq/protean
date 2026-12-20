from protean.fields import List, String

UNKNOWN = object()


def make_code():
    return "X"


class CustomType:
    pass


class Order:
    empty_list = String(default=[])
    empty_dict = String(default={})
    empty_set = String(default={1, 2})
    lambda_default = String(default=lambda: "X")
    unknown = String(default=make_code())
    items = List(content_type=CustomType)
    bad_messages = String(error_messages=[])
    bad_keys = String(error_messages={1: "Bad"})
