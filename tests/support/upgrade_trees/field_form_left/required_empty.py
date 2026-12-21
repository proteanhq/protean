from protean.fields import Dict, List, String


class Order:
    tags = List(content_type=String, required=True)
    metadata = Dict(required=True)
    nickname = String(max_length=20, default="anon")
    required_text = String(max_length=20, required=True)
    optional_text = String(max_length=20, default=None)
    empty_text = String(max_length=20, default="")
