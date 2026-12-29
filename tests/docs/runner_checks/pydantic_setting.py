from pydantic import ConfigDict

from protean import Aggregate


class Account(Aggregate):
    model_config = ConfigDict(str_to_lower=True)

    name: str | None = None
