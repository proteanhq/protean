from protean import Aggregate
from protean.fields import field


class Person(Aggregate):
    first_name: str = field(max_length=50)
    last_name: str = field(max_length=50)
    age: int = 21
