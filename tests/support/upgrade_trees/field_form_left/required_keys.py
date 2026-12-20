from protean.fields import Integer, List, String


class Order:
    nickname = String(
        max_length=20, default="anon", error_messages={"required": "Give one"}
    )
    count = Integer(default=0, error_messages={"required": "Give one"})
    tags = List(
        content_type=String, default=None, error_messages={"required": "Give one"}
    )
