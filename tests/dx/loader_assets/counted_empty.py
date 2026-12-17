"""An asset that writes a line to ``runs.log`` each time it runs, and declares no element."""

from pathlib import Path

from protean import Domain

with (Path(__file__).parent / "runs.log").open("a") as log:
    log.write("run\n")

domain = Domain(name="Counted")

domain.init()
