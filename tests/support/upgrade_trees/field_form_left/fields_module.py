from protean import fields


class Order:
    code = fields.String(max_length=5, required=True)
