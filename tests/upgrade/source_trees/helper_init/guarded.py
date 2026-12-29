try:
    from .setup import start
except ImportError:
    start = None

__all__ = ["start"]
