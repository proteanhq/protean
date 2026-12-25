from shop import Order, d

from protean import Index

LINKS = [Index("buyer")]
d.register(Order, indexes=LINKS)
