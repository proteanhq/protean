# --8<-- [start:identity_function]
import random

from protean import Domain


def generate_id():
    return "custom-id-" + str(random.randint(1000, 9999))


domain = Domain(
    config={"identity_strategy": "function"},
    identity_function=generate_id,
)
# --8<-- [end:identity_function]

domain.init()
