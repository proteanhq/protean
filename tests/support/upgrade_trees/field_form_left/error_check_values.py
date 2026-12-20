from protean.fields import Integer, String


class Order:
    code = String(unique=False, error_messages={"unique": "Unique"})
    note = String(description="Note", error_messages={"description": "Describe"})
    count = Integer(frozen=True, default=0, error_messages={"frozen": "Freeze"})
