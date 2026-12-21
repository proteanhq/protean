import atexit

from protean import Domain

domain = Domain(name="McpAtexit")

atexit.register(print, "ATEXIT")
