import os
import sys

from protean import Aggregate, Domain
from protean.fields import String

# Each run of this file adds a line to the file the environment names. The line
# says whether the loader entered this module in sys.modules before it ran.
with open(os.environ["RUN_COUNT_FILE"], "a", encoding="utf-8") as count:
    count.write(f"ran, in sys.modules: {__name__ in sys.modules}\n")

domain = Domain(name="Counted")


class Thing(Aggregate):
    name: String()


domain.init()
