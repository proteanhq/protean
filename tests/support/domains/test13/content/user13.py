from protean import Aggregate
from protean.fields import String


class User(Aggregate):
    first_name: String(max_length=50)
    last_name: String(max_length=50)
