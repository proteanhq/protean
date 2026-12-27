"""Build ``Order(x=...)`` from the ``shop`` module of a tree and print the text that ``x`` holds.

Usage: ``python raw_text.py <tree>``. The test runs this in a fresh process for
each tree, so the two trees never share ``sys.modules``.
"""

import importlib
import json
import sys

sys.path.insert(0, sys.argv[1])
shop = importlib.import_module("shop")
shop.d.init()
with shop.d.domain_context():
    print(json.dumps(shop.Order(x="<b>a</b> & <script>").x))
