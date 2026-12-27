from pydantic import ConfigDict

from protean import Aggregate
from protean.fields import String


class Account(Aggregate):
    model_config = ConfigDict(str_to_lower=True)

    name: String()
