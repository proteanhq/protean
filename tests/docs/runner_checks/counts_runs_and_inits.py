import os

from protean import Aggregate, Domain
from protean.fields import String

# Each run of this file adds a line to the file the environment names.
with open(os.environ["RUN_COUNT_FILE"], "a", encoding="utf-8") as count:
    count.write("ran\n")

domain = Domain(name="Counted")


class Thing(Aggregate):
    name: String()


domain.init()
