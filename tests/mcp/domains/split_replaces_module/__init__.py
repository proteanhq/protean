import sys
from pathlib import Path

__path__.append(str(Path(__path__[0]).parent / f"{__name__}_second" / __name__))


class Wrapper:
    def __init__(self, module):
        self.module = module

    def __getattr__(self, name):
        return getattr(self.module, name)


sys.modules[__name__] = Wrapper(sys.modules[__name__])
