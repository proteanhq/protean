"""An asset that writes a line to ``runs.log`` each time it runs."""

from pathlib import Path

from protean import Aggregate, Domain
from protean.fields import String

with (Path(__file__).parent / "runs.log").open("a") as log:
    log.write("run\n")

domain = Domain(name="Counted")


class Thing(Aggregate):
    name = String()


domain.init()
