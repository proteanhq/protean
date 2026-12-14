import atexit


class Cleanup:
    pass


atexit.register(Cleanup, timeout=5)

bus = object()


@bus.event
class NotProtean:
    pass
