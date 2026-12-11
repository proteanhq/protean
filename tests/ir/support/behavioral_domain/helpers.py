"""Module of the domain package that registers no element.

The index parses the whole package, so it indexes the class here with no role
tags. A walk driven by the registered elements would skip this module.
"""


class LabelFormatter:
    def format(self, label: str) -> str:
        return label.strip()

    def _pad(self, label: str) -> str:
        return f" {label} "
