import multiprocessing
import sys

from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="Spawned")


class Product(Aggregate):
    name = String()


def build():
    domain.init()
    with domain.domain_context():
        print("built", Product(name="Lamp").name, flush=True)


if __name__ == "__main__":
    process = multiprocessing.get_context(sys.argv[1]).Process(target=build)
    process.start()
    process.join()
    sys.exit(process.exitcode)
